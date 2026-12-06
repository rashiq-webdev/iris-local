//! The supervised video worker: `jarvis-video worker <monitor> <profile> [--identify-output] [--parent-pid N]`.
//!
//! It speaks exactly the protocol of `jarvis_core/video_worker.py` (the Python parent, `video_stream.VideoSession`, is the
//! permission authority and the fallback):
//!
//! * stdin, one JSON object per line: `{"op":"next","key":bool}`, `{"op":"profile","name":p}`, `{"op":"stop"}`;
//! * stdout, one message per `next`: 4-byte big-endian header length, JSON header (with `size`), payload. `frame`
//!   (Annex B payload), `idle` (nothing encoded; `reopen:true` when capture was lost) or `error`.
//!
//! Safety rules enforced here (see docs/performance/SECURITY_REVIEW.md): exact monitor identity with
//! `--identify-output`; exit on stdin EOF, on the parent process ending, and after 30 s without a request; no capture
//! of a secure desktop and no other capture method; strict input validation (a bad line is an error message and exit);
//! one flushed message per reply, so a crash never leaves half of a message the parent could mistake for a frame.

use std::io::BufReader;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc;
use std::time::{Duration, Instant};

use jarvis_common::write_message;

use crate::encoder::{self, Encoder, EncoderConfig, RateControl};
use crate::gpu::{Acquired, Gpu, Pipeline};
use crate::logic::{codec_string, decide, json_string, parse_annexb, parse_request, profile, read_line_capped, Decision, Profile, Request, Schedule, MAX_ENCODED_BYTES, MAX_LINE};
use crate::monitor::{self, MonitorInfo};

/// The parent refuses payloads over 20 MB (`video_stream.VideoSession._next`).
const PARENT_MAX_PAYLOAD: usize = MAX_ENCODED_BYTES;
/// No request for this long: the parent is gone or stuck, exit.
const IDLE_EXIT: Duration = Duration::from_secs(30);
/// One request taking longer than this is a hang: exit (the parent kills it after 8 s anyway).
const REQUEST_WATCHDOG_MS: u64 = 20_000;
/// `Worker.frame` gives up after this many consecutive capture failures.
const MAX_FAILURES: u32 = 6;
/// Longest a forced keyframe waits for the very first picture of a new capture.
const FIRST_PICTURE_WAIT: Duration = Duration::from_secs(3);

#[derive(Debug, PartialEq, Eq)]
pub struct WorkerArgs {
    pub monitor: usize,
    pub profile: Profile,
    pub identify: bool,
    pub parent_pid: Option<u32>,
}

/// Arguments after `worker`: `<monitor> <profile> [--identify-output] [--parent-pid N]`. Nothing is ignored: an unknown
/// option, an unknown profile or a missing value is an error.
pub fn parse_args(args: &[String]) -> Result<WorkerArgs, String> {
    let mut it = args.iter();
    let monitor = it.next().ok_or("worker needs a monitor index")?.parse::<usize>().map_err(|_| "the monitor must be a number")?;
    let name = it.next().ok_or("worker needs a profile name")?;
    let profile = profile(name).ok_or_else(|| format!("unknown profile {name:?}"))?;
    let (mut identify, mut parent_pid) = (false, None);
    while let Some(flag) = it.next() {
        match flag.as_str() {
            "--identify-output" => identify = true,
            "--parent-pid" => parent_pid = Some(it.next().ok_or("--parent-pid needs a value")?.parse::<u32>().ok().filter(|p| *p > 0).ok_or("--parent-pid needs a process id")?),
            other => return Err(format!("unknown option {other}")),
        }
    }
    Ok(WorkerArgs { monitor, profile, identify, parent_pid })
}

// ---- output ---------------------------------------------------------------------------------------------------

/// Write one message and flush it. The header text is `body` (an unclosed JSON object) plus `"size"`.
fn send(body: &str, payload: &[u8]) {
    let header = format!("{body},\"size\":{}}}", payload.len());
    let stdout = std::io::stdout();
    let mut out = stdout.lock();
    // write_message flushes; stdout is held for the whole message so two threads never interleave their bytes.
    if write_message(&mut out, &header, payload).is_err() {
        hard_exit(0); // the parent closed the pipe: it is gone
    }
}

fn error_body(message: &str) -> String {
    let short: String = message.chars().take(200).collect();
    format!("{{\"type\":\"error\",\"message\":{}", json_string(&short))
}

fn send_error(message: &str) {
    send(&error_body(message), b"");
}

/// End the process at once, without running other threads' or the DLLs' shutdown code (a thread may be blocked inside a
/// hardware encoder call and must not delay the exit).
fn hard_exit(code: u32) -> ! {
    use windows::Win32::System::Threading::{GetCurrentProcess, TerminateProcess};
    // SAFETY: GetCurrentProcess is a pseudo-handle that needs no closing; TerminateProcess on it ends this process.
    unsafe {
        let _ = TerminateProcess(GetCurrentProcess(), code);
    }
    std::process::exit(code as i32)
}

// ---- helper threads -----------------------------------------------------------------------------------------------

static BUSY_SINCE_MS: AtomicU64 = AtomicU64::new(0);

fn now_ms(epoch: Instant) -> u64 {
    epoch.elapsed().as_millis() as u64 + 1 // never 0: 0 means "not busy"
}

/// Exit when the parent process ends. Fails (so the worker refuses to run) if the parent cannot be opened.
fn watch_parent(pid: u32) -> Result<(), String> {
    use windows::Win32::Foundation::HANDLE;
    use windows::Win32::System::Threading::{OpenProcess, WaitForSingleObject, INFINITE, PROCESS_SYNCHRONIZE};
    // SAFETY: OpenProcess with SYNCHRONIZE only lets us wait on the process; the handle lives for the whole run.
    let handle = unsafe { OpenProcess(PROCESS_SYNCHRONIZE, false, pid) }.map_err(|e| format!("cannot watch the parent process {pid}: {e}"))?;
    let raw = handle.0 as usize;
    std::thread::spawn(move || {
        let handle = HANDLE(raw as *mut core::ffi::c_void);
        // SAFETY: `handle` is the live process handle opened above; waiting on it is read-only.
        unsafe {
            WaitForSingleObject(handle, INFINITE);
        }
        eprintln!("the parent process ended; exiting");
        hard_exit(0);
    });
    Ok(())
}

fn start_watchdog(epoch: Instant) {
    std::thread::spawn(move || loop {
        std::thread::sleep(Duration::from_secs(1));
        let since = BUSY_SINCE_MS.load(Ordering::Relaxed);
        if since != 0 && now_ms(epoch).saturating_sub(since) > REQUEST_WATCHDOG_MS {
            eprintln!("watchdog: one request made no progress for {} s; exiting", REQUEST_WATCHDOG_MS / 1000);
            hard_exit(3);
        }
    });
}

/// Reads and validates stdin on its own thread. A clean end of input ends the process at once; a bad line is an error
/// message and exit. Valid requests go through a small bounded queue.
fn start_reader() -> mpsc::Receiver<Request> {
    let (tx, rx) = mpsc::sync_channel::<Request>(8);
    std::thread::spawn(move || {
        let mut input = BufReader::with_capacity(8192, std::io::stdin());
        loop {
            match read_line_capped(&mut input, MAX_LINE) {
                Ok(None) => hard_exit(0), // stdin closed: the parent is done with us
                Ok(Some(line)) => match parse_request(&line) {
                    Ok(request) => {
                        if tx.send(request).is_err() {
                            return;
                        }
                    }
                    Err(message) => {
                        send_error(&format!("bad request: {message}"));
                        hard_exit(2);
                    }
                },
                Err(message) => {
                    send_error(&format!("bad request: {message}"));
                    hard_exit(2);
                }
            }
        }
    });
    rx
}

// ---- the engine ------------------------------------------------------------------------------------------------

enum OpenError {
    /// Worth retrying with backoff (a secure desktop, a display change in progress, an encoder that did not start).
    Retry(String),
    /// The worker must not capture: identity cannot be established or the output is not the requested one.
    Fatal(String),
}

struct Reply {
    body: String,
    payload: bool,
}

/// Everything that exists while a capture is open. Field order is drop order: the encoder goes before the device.
struct Open {
    encoder: Option<Encoder>,
    pipe: Pipeline,
    gpu: Gpu,
    tag: &'static str,
    capture_target: Option<String>,
    generation: Option<u32>,
    started: Instant,
    schedule: Schedule,
}

struct Engine {
    args: WorkerArgs,
    profile: Profile,
    /// The profile changed while a capture was open: rebuild the scaler and encoder at the next request.
    rebuild: bool,
    open: Option<Open>,
    failures: u32,
    need_key: bool,
    payload: Vec<u8>,
    runtime_ready: bool,
    /// The CCD target path first proven for this worker's monitor (identify mode). Every reopen must prove the same one,
    /// so a monitor that is swapped, unplugged or re-pointed while the session lives ends it instead of showing a
    /// different screen than the one the parent authorised.
    pinned: Option<String>,
    /// The monitor list when the capture last opened, to say why a later loss happened.
    topology: Option<monitor::Snapshot>,
}

fn ms(since: Instant) -> f64 {
    since.elapsed().as_secs_f64() * 1000.0
}

/// A stable tag for the header's "encoder" field from the MFT's name.
fn encoder_tag(name: &str) -> &'static str {
    let lower = name.to_lowercase();
    if lower.contains("intel") {
        "mf-intel-qsv"
    } else if lower.contains("nvidia") {
        "mf-nvidia"
    } else if lower.contains("amd") {
        "mf-amd"
    } else {
        "mf-hardware"
    }
}

fn encoder_config(profile: Profile, size: (u32, u32)) -> EncoderConfig {
    // Capped VBR like the Python worker: a mean of two thirds of the profile's rate, a peak of the full rate (CBR padded
    // a still screen to the full rate).
    EncoderConfig { width: size.0, height: size.1, fps: profile.fps, bitrate: profile.bitrate * 2 / 3, max_bitrate: profile.bitrate, rate_control: RateControl::CappedVbr }
}

impl Engine {
    fn new(args: WorkerArgs) -> Engine {
        let profile = args.profile;
        Engine { args, profile, rebuild: false, open: None, failures: 0, need_key: true, payload: Vec::new(), runtime_ready: false, pinned: None, topology: None }
    }

    fn set_profile(&mut self, requested: Profile) {
        if requested != self.profile {
            self.profile = requested;
            self.rebuild = self.open.is_some();
            self.need_key = true; // the next frame is a keyframe
        }
    }

    fn open(&mut self) -> Result<Open, OpenError> {
        use OpenError::{Fatal, Retry};
        let identify = self.args.identify;
        if !self.runtime_ready {
            encoder::startup().map_err(Retry)?;
            self.runtime_ready = true;
        }
        let before = monitor::generation();
        if identify && before.is_none() {
            return Err(Fatal("this Windows does not report the display generation, so the monitor cannot be identified".into()));
        }
        let monitors = monitor::list_monitors().map_err(Retry)?;
        let monitor: MonitorInfo = match monitors.get(self.args.monitor) {
            Some(m) => m.clone(),
            None if identify => return Err(Fatal(format!("monitor {} does not exist ({} found)", self.args.monitor, monitors.len()))),
            None => monitors[0].clone(),
        };
        let strict = |e: String| if identify { Fatal(e) } else { Retry(e) };
        let (adapter, output, rect) = monitor::find_output(&monitor.device).map_err(strict)?;
        if (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top) != (monitor.x, monitor.y, monitor.w, monitor.h) {
            let message = format!("the DXGI output {} is not at the monitor's position and size", monitor.device);
            return Err(if monitor::generation() != before { Retry(message) } else { strict(message) });
        }
        let gpu = Gpu::open_output(&adapter, &output).map_err(Retry)?;
        let capture_target = if identify {
            let target = monitor::capture_path(&monitor.device, &monitor);
            if monitor::generation() != before {
                return Err(Retry("the display configuration changed while the monitor was being identified".into()));
            }
            let target = target.ok_or_else(|| Fatal(format!("cannot establish the identity of monitor {} ({}): no single matching display path", monitor.index, monitor.device)))?;
            if let Err(why) = monitor::check_pin(self.pinned.as_deref(), &target) {
                return Err(Fatal(why));
            }
            Some(target)
        } else {
            None
        };
        let pipe = gpu.pipeline(self.profile.longest, self.profile.fps).map_err(Retry)?;
        let mut rejected = Vec::new();
        let encoder = Encoder::open(&gpu.device, &encoder_config(self.profile, pipe.target), &mut rejected).map_err(Retry)?;
        if monitor::generation() != before {
            return Err(Retry("the display configuration changed while the capture was opening".into()));
        }
        let tag = encoder_tag(&encoder.name);
        if identify {
            self.pinned = capture_target.clone();
        }
        self.topology = monitor::snapshot().ok();
        eprintln!("opened monitor {} ({}) on {}, {}x{} -> {}x{}, encoder {} ({})", monitor.index, monitor.device, gpu.adapter_name, gpu.source.0, gpu.source.1, pipe.target.0, pipe.target.1, encoder.name, tag);
        Ok(Open { encoder: Some(encoder), pipe, gpu, tag, capture_target, generation: before, started: Instant::now(), schedule: Schedule::new(self.profile.fps) })
    }

    /// A profile change on an open capture: a new scaler and encoder; the duplication and the retained picture stay.
    fn rebuild_open(&mut self) -> Result<(), String> {
        let profile = self.profile;
        let o = self.open.as_mut().ok_or("not open")?;
        o.encoder = None; // release the old hardware session first
        o.gpu.flush();
        let old = std::mem::replace(&mut o.pipe, o.gpu.pipeline(profile.longest, profile.fps)?);
        drop(old);
        o.gpu.flush();
        let mut rejected = Vec::new();
        o.encoder = Some(Encoder::open(&o.gpu.device, &encoder_config(profile, o.pipe.target), &mut rejected)?);
        o.started = Instant::now();
        o.schedule = Schedule::new(profile.fps);
        Ok(())
    }

    /// Capture was lost (a secure desktop, a display change, a failed open): the Python worker's reopen path. Back off,
    /// tell the parent to expect a keyframe, and give up with an error after repeated failures.
    fn lost(&mut self, why: &str) -> Result<Reply, String> {
        self.failures += 1;
        self.open = None;
        let change = match (&self.topology, monitor::snapshot()) {
            (Some(before), Ok(after)) => match monitor::classify(before, &after, self.args.monitor) {
                monitor::Change::None => "display layout unchanged".to_string(),
                monitor::Change::Reconfigured => "monitor reconfigured (resolution, position or scale)".to_string(),
                monitor::Change::Count { before, after } => format!("monitor count changed {before} -> {after}"),
                monitor::Change::Replaced => "a different display now has this monitor number".to_string(),
            },
            _ => "display layout unknown".to_string(),
        };
        eprintln!("capture lost ({}): {why} [{change}]", self.failures);
        if self.failures > MAX_FAILURES {
            return Err(format!("The screen can't be captured: {why}"));
        }
        std::thread::sleep(Duration::from_secs_f64((0.25 * 2f64.powi(self.failures as i32)).min(2.0)));
        Ok(Reply { body: "{\"type\":\"idle\",\"reopen\":true".into(), payload: false })
    }

    fn idle(timing: &str) -> Reply {
        Reply { body: format!("{{\"type\":\"idle\",\"timing_ms\":{timing}"), payload: false }
    }

    /// Answer one `next`. Err is a message to send as an `error` reply before exiting.
    fn frame(&mut self, key_requested: bool) -> Result<Reply, String> {
        let started = Instant::now();
        if self.open.is_some() && self.rebuild {
            self.rebuild = false;
            if let Err(e) = self.rebuild_open() {
                return self.lost(&e);
            }
        }
        if self.open.is_none() {
            match self.open() {
                Ok(open) => {
                    self.open = Some(open);
                    self.need_key = true; // a new capture always owes a keyframe (the Python worker's open() does the same)
                }
                Err(OpenError::Fatal(message)) => return Err(message),
                Err(OpenError::Retry(message)) => return self.lost(&message),
            }
        }
        let identify = self.args.identify;
        let want_key = key_requested || self.need_key;
        let o = self.open.as_mut().ok_or("not open")?;
        if identify && monitor::generation() != o.generation {
            return self.lost("The capture output changed.");
        }

        // Pace to the profile's rate, then wait for the desktop to present something new.
        let epoch = o.started;
        let delay = o.schedule.delay(epoch.elapsed().as_secs_f64());
        if delay > 0.0 {
            std::thread::sleep(Duration::from_secs_f64(delay));
        }
        let waiting = Instant::now();
        let deadline = waiting + Duration::from_secs_f64(o.schedule.interval().max(0.008));
        let hard_deadline = waiting + FIRST_PICTURE_WAIT;
        let mut new_frame = None;
        let decision = loop {
            let now = Instant::now();
            let have_last = o.gpu.has_last();
            // With a keyframe owed and a picture retained there is nothing to wait for: poll, then re-encode the last one.
            let timeout_ms = if want_key && have_last { 0 } else { deadline.saturating_duration_since(now).as_millis().min(1000) as u32 };
            if timeout_ms == 0 && !(want_key && have_last) {
                break Decision::Idle;
            }
            match o.gpu.acquire(timeout_ms) {
                Err(e) => return self.lost(&e), // refused, access lost, mode change: never worked around
                Ok(Acquired::Timeout) => match decide(false, want_key, have_last) {
                    Decision::KeepWaiting if Instant::now() < hard_deadline => continue,
                    Decision::KeepWaiting => break Decision::Idle,
                    other => break other,
                },
                Ok(Acquired::Frame(frame)) => {
                    // A frame with no present time is only the mouse pointer moving: the desktop did not change, but a
                    // pointer that would now be drawn differently is worth a frame (paced to the profile's rate by the
                    // schedule). A still pointer on a still desktop stays idle.
                    // (A new capture's first picture is always usable, it is the whole desktop.)
                    let changed = frame.info.LastPresentTime != 0 || frame.pointer_dirty || (want_key && !have_last);
                    let decision = decide(changed, want_key, have_last);
                    match decision {
                        Decision::EncodeNew { .. } => {
                            new_frame = Some(frame);
                            break decision;
                        }
                        Decision::Idle if Instant::now() < deadline => {
                            o.gpu.release();
                            continue;
                        }
                        Decision::KeepWaiting if Instant::now() < hard_deadline => {
                            o.gpu.release();
                            continue;
                        }
                        Decision::KeepWaiting => {
                            o.gpu.release();
                            break Decision::Idle;
                        }
                        other => {
                            o.gpu.release();
                            break other;
                        }
                    }
                }
            }
        };
        let capture_ms = ms(waiting);
        let acquired_at = o.started.elapsed().as_secs_f64(); // the schedule counts from here, so the period is max(interval, work)
        let checked = Instant::now();
        if identify && monitor::generation() != o.generation {
            if new_frame.is_some() {
                o.gpu.release();
            }
            return self.lost("The capture output changed.");
        }
        let change_ms = ms(checked);
        if decision == Decision::Idle {
            return Ok(Self::idle(&format!("{{\"capture\":{capture_ms:.3},\"change_check\":{change_ms:.3}}}")));
        }

        // Convert on the GPU (and keep a GPU copy of what is encoded), then encode.
        let converting = Instant::now();
        let converted = match new_frame {
            Some(frame) => {
                // The kept copy has the pointer drawn on it: it is what is converted, and what a later forced keyframe re-encodes.
                let kept = o.gpu.keep(&frame.texture);
                o.gpu.release();
                kept.and_then(|()| o.gpu.convert_last(&mut o.pipe))
            }
            None => o.gpu.convert_last(&mut o.pipe),
        };
        let converted = match converted {
            Ok(texture) => texture,
            Err(e) => return self.lost(&e),
        };
        let convert_ms = ms(converting);

        let encoding = Instant::now();
        let encoder = o.encoder.as_mut().ok_or("no encoder")?;
        if want_key {
            encoder.force_key();
        }
        let pts = o.started.elapsed().as_nanos() as i64 / 100;
        let duration = 10_000_000i64 / self.profile.fps as i64;
        self.payload.clear();
        encoder.submit(&converted, pts, duration).map_err(|e| format!("Encoding failed: {e}"))?;
        encoder.receive(&mut self.payload).map_err(|e| format!("Encoding failed: {e}"))?;
        let encode_ms = ms(encoding);
        o.schedule.mark(acquired_at);
        if self.payload.is_empty() {
            return Ok(Self::idle(&format!("{{\"capture\":{capture_ms:.3},\"convert_scale\":{convert_ms:.3},\"change_check\":{change_ms:.3},\"encode\":{encode_ms:.3}}}")));
        }
        let unit = parse_annexb(&self.payload);
        if want_key && !unit.is_idr() {
            return Err("the encoder did not produce the requested keyframe".into());
        }
        if unit.is_idr() && !unit.is_self_contained_key() {
            return Err("the encoder produced a keyframe without SPS and PPS".into());
        }
        self.failures = 0;
        self.need_key = false;
        let key = unit.is_idr();
        let mut body = format!("{{\"type\":\"frame\",\"key\":{key}");
        if key {
            match codec_string(&self.payload) {
                Some(codec) => body.push_str(&format!(",\"codec\":{}", json_string(&codec))),
                None => body.push_str(",\"codec\":null"),
            }
        }
        body.push_str(&format!(",\"w\":{},\"h\":{},\"encoder\":{},\"capture\":\"dxgi\"", o.pipe.target.0, o.pipe.target.1, json_string(o.tag)));
        if let Some(target) = &o.capture_target {
            body.push_str(&format!(",\"capture_target\":{}", json_string(target)));
        }
        body.push_str(&format!(
            ",\"ms\":{:.1},\"timing_ms\":{{\"capture\":{capture_ms:.3},\"convert_scale\":{convert_ms:.3},\"change_check\":{change_ms:.3},\"encode\":{encode_ms:.3}}}",
            ms(started)
        ));
        Ok(Reply { body, payload: true })
    }
}

/// Diagnostic for the robustness soak: `jarvis-video open-soak <cycles> <pipeline|encoder|both> [profile]` opens (and releases) the
/// scaler pipeline and/or the hardware encoder over and over on monitor 0 and prints this process's handle count every 20
/// cycles, to say which of the two a leak belongs to. Not used by the worker.
pub fn open_soak(args: &[String]) -> i32 {
    use windows::Win32::System::Threading::{GetCurrentProcess, GetProcessHandleCount};
    let cycles: u32 = args.first().and_then(|v| v.parse().ok()).filter(|v| (1..=100_000).contains(v)).unwrap_or(100);
    let what = args.get(1).map(String::as_str).unwrap_or("both");
    let profile = profile(args.get(2).map(String::as_str).unwrap_or("balanced")).unwrap_or_else(|| profile("balanced").expect("balanced exists"));
    if let Err(e) = encoder::startup() {
        eprintln!("{e}");
        return 1;
    }
    let (gpu, mut pipe) = match Gpu::open(0, profile.longest, profile.fps) {
        Ok(opened) => opened,
        Err(e) => {
            eprintln!("{e}");
            return 1;
        }
    };
    let handles = || {
        let mut count = 0u32;
        // SAFETY: GetProcessHandleCount writes one u32 for the current process.
        unsafe {
            let _ = GetProcessHandleCount(GetCurrentProcess(), &mut count);
        }
        count
    };
    let start = handles();
    println!("start handles={start}");
    for cycle in 1..=cycles {
        if what != "encoder" {
            match gpu.pipeline(profile.longest, profile.fps) {
                Ok(next) => pipe = next,
                Err(e) => {
                    eprintln!("{e}");
                    return 1;
                }
            }
            gpu.flush();
        }
        if what != "pipeline" {
            let mut rejected = Vec::new();
            match Encoder::open(&gpu.device, &encoder_config(profile, pipe.target), &mut rejected) {
                Ok(encoder) => drop(encoder),
                Err(e) => {
                    eprintln!("{e}");
                    return 1;
                }
            }
            gpu.flush();
        }
        if cycle % 20 == 0 {
            println!("cycle {cycle} handles +{}", handles() as i64 - start as i64);
        }
    }
    0
}

/// Run the worker until it is told to stop or something ends it. Returns the exit code.
pub fn run(args: WorkerArgs) -> i32 {
    monitor::set_dpi_aware();
    // SAFETY: timeBeginPeriod only raises this process's timer resolution request; it takes a plain integer. The 1 ms
    // timer is needed for 60 fps pacing (see NATIVE_BENCHMARKS.md).
    unsafe {
        windows::Win32::Media::timeBeginPeriod(1);
    }
    if let Some(pid) = args.parent_pid {
        if let Err(message) = watch_parent(pid) {
            send_error(&message);
            return 2;
        }
    }
    let epoch = Instant::now();
    start_watchdog(epoch);
    let requests = start_reader();
    let mut engine = Engine::new(args);
    loop {
        match requests.recv_timeout(IDLE_EXIT) {
            Err(mpsc::RecvTimeoutError::Timeout) => {
                eprintln!("no request for {} s; exiting", IDLE_EXIT.as_secs());
                return 4;
            }
            Err(mpsc::RecvTimeoutError::Disconnected) | Ok(Request::Stop) => return 0,
            Ok(Request::Profile(p)) => engine.set_profile(p),
            Ok(Request::Next { key }) => {
                BUSY_SINCE_MS.store(now_ms(epoch), Ordering::Relaxed);
                let reply = engine.frame(key);
                BUSY_SINCE_MS.store(0, Ordering::Relaxed);
                match reply {
                    Ok(reply) => {
                        if reply.payload && engine.payload.len() > PARENT_MAX_PAYLOAD {
                            send_error("the encoded frame is larger than the parent accepts");
                            return 1;
                        }
                        send(&reply.body, if reply.payload { &engine.payload } else { b"" });
                    }
                    Err(message) => {
                        send_error(&message);
                        return 1;
                    }
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn args(list: &[&str]) -> Vec<String> {
        list.iter().map(|s| s.to_string()).collect()
    }

    #[test]
    fn arguments_are_strict() {
        let ok = parse_args(&args(&["1", "low", "--identify-output", "--parent-pid", "1234"])).unwrap();
        assert_eq!((ok.monitor, ok.profile.name, ok.identify, ok.parent_pid), (1, "low", true, Some(1234)));
        let plain = parse_args(&args(&["0", "balanced"])).unwrap();
        assert!(!plain.identify && plain.parent_pid.is_none());
        for bad in [&[][..], &["0"], &["x", "low"], &["0", "ultra"], &["0", "low", "--synthetic"], &["0", "low", "--parent-pid"], &["0", "low", "--parent-pid", "0"], &["0", "low", "--parent-pid", "abc"], &["-1", "low"]] {
            assert!(parse_args(&args(bad)).is_err(), "accepted {bad:?}");
        }
    }

    #[test]
    fn encoder_tags_are_stable() {
        assert_eq!(encoder_tag("Intel(R) Quick Sync Video H.264 Encoder MFT"), "mf-intel-qsv");
        assert_eq!(encoder_tag("NVIDIA H.264 Encoder MFT"), "mf-nvidia");
        assert_eq!(encoder_tag("AMDh264Encoder"), "mf-amd");
        assert_eq!(encoder_tag("unnamed hardware encoder"), "mf-hardware");
    }

    #[test]
    fn error_messages_are_valid_json_and_short() {
        let body = error_body(&format!("bad \"quote\" and \\ backslash {}", "x".repeat(500)));
        assert!(body.starts_with("{\"type\":\"error\",\"message\":\"bad \\\"quote\\\" and \\\\ backslash "));
        assert!(body.len() < 260);
    }

    #[test]
    fn the_encoder_gets_two_thirds_as_mean_and_the_full_rate_as_peak() {
        let c = encoder_config(profile("balanced").unwrap(), (1920, 1080));
        assert_eq!((c.bitrate, c.max_bitrate, c.fps), (4_000_000, 6_000_000, 30));
    }
}
