//! jarvis-audio: a proof-of-concept native audio worker. It speaks the same pull protocol as jarvis_core/audio_worker.py
//! and mic_worker.py (one hello record, then one record per "N" request) so the Python supervisor can swap it in.
//!
//!   jarvis-audio info
//!   jarvis-audio worker loopback [--parent-pid PID] [--limit-seconds N]
//!   jarvis-audio worker mic --parent-pid PID [--limit-seconds N]      (only when built with --features mic)
//!   jarvis-audio bench-encode [SECONDS]
//!
//! The worker never decides who may listen. The Python supervisor authorises the phone, shows the visible notice, enforces
//! the session limit and the emergency stop; this process only refuses to outlive its parent (the notice owner) and keeps
//! its own copy of the time limit as a second line of defence. The microphone mode will not start without a parent PID.

mod capture;
mod logic;

use capture::{Capture, Source};
use logic::*;
use std::io::{Read, Write};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use std::time::{Duration, Instant};

/// Exit codes shared with the Python mic worker's convention (jarvis_core/mic_worker.py).
const EXIT_STOPPED: i32 = 20;
const EXIT_NOTICE_UNAVAILABLE: i32 = 21;
const EXIT_TIME_LIMIT: i32 = 22;
const EXIT_AUDIO_UNAVAILABLE: i32 = 23;

/// Bumped when the protocol or the capability table changes; the supervisor checks it before it ever starts a session.
const PROTOCOL: u32 = 1;

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let code = match args.first().map(String::as_str) {
        Some("info") => info(),
        Some("worker") => worker(&args[1..]),
        Some("bench-encode") => bench_encode(args.get(1).and_then(|s| s.parse().ok()).unwrap_or(10.0)),
        _ => {
            eprintln!("usage: jarvis-audio info | worker loopback|mic [--parent-pid PID] [--limit-seconds N] | bench-encode [SECONDS]");
            2
        }
    };
    std::process::exit(code);
}

fn info() -> i32 {
    println!(
        r#"{{"name":"jarvis-audio","version":"{}","protocol":{PROTOCOL},"modes":[{}],"codec":"opus","sampleRate":{RATE},"channels":{CHANNELS},"samples":{FRAME},"opus":"{}"}}"#,
        env!("CARGO_PKG_VERSION"),
        if cfg!(feature = "mic") { r#""loopback","mic""# } else { r#""loopback""# },
        opus::version().replace('"', "")
    );
    0
}

struct Options {
    source: Source,
    parent: Option<u32>,
    limit: Option<Duration>,
}

fn parse(args: &[String]) -> Result<Options, String> {
    let source = match args.first().map(String::as_str) {
        Some("loopback") => Source::Loopback,
        Some("mic") if cfg!(feature = "mic") => Source::Microphone,
        Some("mic") => return Err("microphone mode is not built into this worker".into()),
        _ => return Err("expected loopback or mic".into()),
    };
    let (mut parent, mut limit) = (None, None);
    let mut rest = args[1..].iter();
    while let Some(flag) = rest.next() {
        let value = rest.next().ok_or("missing value")?;
        match flag.as_str() {
            "--parent-pid" => parent = Some(value.parse().map_err(|_| "bad pid")?),
            "--limit-seconds" => limit = Some(Duration::from_secs(value.parse().map_err(|_| "bad limit")?)),
            _ => return Err(format!("unknown option {flag}")),
        }
    }
    Ok(Options { source, parent, limit })
}

/// True while `pid` is a running process. Held open for the whole session so a reused PID cannot fool the check.
struct ParentWatch(Option<windows::Win32::Foundation::HANDLE>);

impl ParentWatch {
    fn new(pid: Option<u32>) -> Result<Self, ()> {
        use windows::Win32::System::Threading::{OpenProcess, PROCESS_SYNCHRONIZE};
        match pid {
            None => Ok(ParentWatch(None)),
            // SAFETY: plain handle open; closed in Drop.
            Some(pid) => unsafe { OpenProcess(PROCESS_SYNCHRONIZE, false, pid).map(|h| ParentWatch(Some(h))).map_err(|_| ()) },
        }
    }

    fn alive(&self) -> bool {
        use windows::Win32::Foundation::WAIT_TIMEOUT;
        use windows::Win32::System::Threading::WaitForSingleObject;
        // SAFETY: the handle is owned by self.
        self.0.map_or(true, |h| unsafe { WaitForSingleObject(h, 0) } == WAIT_TIMEOUT)
    }
}

impl Drop for ParentWatch {
    fn drop(&mut self) {
        if let Some(h) = self.0 {
            // SAFETY: closing our own handle once.
            let _ = unsafe { windows::Win32::Foundation::CloseHandle(h) };
        }
    }
}

fn new_encoder() -> Result<opus::Encoder, String> {
    let mut enc = opus::Encoder::new(RATE, opus::Channels::Stereo, opus::Application::Audio).map_err(|e| e.to_string())?;
    enc.set_bitrate(opus::Bitrate::Bits(96_000)).map_err(|e| e.to_string())?;
    // FFmpeg's libopus wrapper (the Python worker) runs at complexity 10; libopus' own default is lower.
    enc.set_complexity(10).map_err(|e| e.to_string())?;
    // In-band FEC repairs single lost packets over the relay (same settings as the Python worker).
    enc.set_inband_fec(true).map_err(|e| e.to_string())?;
    enc.set_packet_loss_perc(10).map_err(|e| e.to_string())?;
    Ok(enc)
}

fn send<W: Write>(out: &mut W, data: &[u8]) -> bool {
    match frame_record(data) {
        Ok(bytes) => out.write_all(&bytes).and_then(|_| out.flush()).is_ok(),
        Err(_) => false,
    }
}

fn worker(args: &[String]) -> i32 {
    let mut out = std::io::stdout().lock();
    let options = match parse(args) {
        Ok(o) => o,
        Err(e) => {
            send(&mut out, error_json(&e).as_bytes());
            return 2;
        }
    };
    // The microphone only runs under a supervisor that owns the visible notice: no parent, no microphone.
    if options.source == Source::Microphone && options.parent.is_none() {
        send(&mut out, error_json("The microphone needs the Jarvis notice process.").as_bytes());
        return EXIT_NOTICE_UNAVAILABLE;
    }
    let Ok(parent) = ParentWatch::new(options.parent) else {
        send(&mut out, error_json("The Jarvis notice process is not running.").as_bytes());
        return EXIT_NOTICE_UNAVAILABLE;
    };
    if !parent.alive() {
        send(&mut out, error_json("The Jarvis notice process is not running.").as_bytes());
        return EXIT_NOTICE_UNAVAILABLE;
    }

    let wanted = Arc::new(AtomicBool::new(false));
    let stopped = Arc::new(AtomicBool::new(false));
    {
        let (wanted, stopped) = (wanted.clone(), stopped.clone());
        std::thread::spawn(move || {
            let mut buf = [0u8; 64];
            let mut stdin = std::io::stdin().lock();
            loop {
                match stdin.read(&mut buf) {
                    Ok(0) | Err(_) => break,
                    Ok(n) => {
                        if buf[..n].contains(&b'N') {
                            wanted.store(true, Ordering::SeqCst);
                        }
                        if buf[..n].iter().any(|&b| b != b'N') {
                            break; // anything but "N" ends the session
                        }
                    }
                }
            }
            stopped.store(true, Ordering::SeqCst);
        });
    }

    let mut encoder = match new_encoder() {
        Ok(e) => e,
        Err(_) => {
            send(&mut out, br#"{"error":"No Opus encoder available."}"#);
            return EXIT_AUDIO_UNAVAILABLE;
        }
    };
    let mut capture = match Capture::open(options.source) {
        Ok(c) => c,
        Err(_) => {
            let message = if options.source == Source::Loopback { "Cannot open the default Windows audio output." } else { "Cannot open the default Windows microphone." };
            send(&mut out, error_json(message).as_bytes());
            return EXIT_AUDIO_UNAVAILABLE;
        }
    };
    if !send(&mut out, hello_json().as_bytes()) {
        return EXIT_STOPPED;
    }

    let started = Instant::now();
    let now_ms = || started.elapsed().as_millis();
    let mut pacing = Pacing::new(0);
    let mut packetizer = Packetizer::default();
    let mut pcm: Vec<i16> = Vec::with_capacity(RATE as usize / 10 * CHANNELS);
    let mut packet = vec![0u8; 4000];
    let mut last_check = Instant::now();

    loop {
        if stopped.load(Ordering::SeqCst) {
            return EXIT_STOPPED;
        }
        if last_check.elapsed() >= Duration::from_millis(50) {
            last_check = Instant::now();
            if !parent.alive() {
                return EXIT_STOPPED;
            }
            if options.limit.is_some_and(|limit| started.elapsed() >= limit) {
                return EXIT_TIME_LIMIT;
            }
        }
        capture.wait(10);
        loop {
            let now = now_ms();
            let got = capture.read(|chunk| {
                pcm.clear();
                f32_to_i16(chunk.samples, &mut pcm);
                (chunk.flags, chunk.stamp_100ns)
            });
            let (flags, stamp) = match got {
                Ok(Some(v)) => v,
                Ok(None) => break,
                Err(_) => return EXIT_AUDIO_UNAVAILABLE,
            };
            if is_stale(capture.now_100ns(), stamp, flags) {
                continue;
            }
            if pacing.gap_since_last_audio(now, flags & FLAG_DISCONTINUITY != 0) {
                let _ = encoder.reset_state();
                packetizer.clear();
            }
            let mut failed = false;
            let mut wanted_now = wanted.load(Ordering::SeqCst);
            packetizer.push(&pcm, |block| {
                let Ok(len) = encoder.encode(block, &mut packet) else { return };
                if let Some(seq) = pacing.on_packet(now_ms(), &mut wanted_now) {
                    wanted.store(false, Ordering::SeqCst);
                    if !send(&mut out, &packet_record(seq, &packet[..len])) {
                        failed = true;
                    }
                }
            });
            if failed {
                return EXIT_STOPPED;
            }
        }
        let mut wanted_now = wanted.load(Ordering::SeqCst);
        if pacing.on_idle(now_ms(), &mut wanted_now) {
            wanted.store(false, Ordering::SeqCst);
            if !send(&mut out, b"") {
                return EXIT_STOPPED;
            }
        }
    }
}

/// Conversion + encode cost of `seconds` of synthetic stereo audio, no device involved. Reports encode time per 20 ms packet and
/// the CPU it would take to encode in real time (percent of one core).
fn bench_encode(seconds: f64) -> i32 {
    let mut encoder = match new_encoder() {
        Ok(e) => e,
        Err(e) => {
            eprintln!("{e}");
            return 1;
        }
    };
    let blocks = (seconds * 50.0) as usize;
    let mut state = 0x1234_5678u32;
    let mut stats = jarvis_common::Stats::default();
    let mut packet = vec![0u8; 4000];
    let mut bytes = 0usize;
    let started = Instant::now();
    let mut floats = vec![0f32; FRAME * CHANNELS];
    let mut pcm = Vec::with_capacity(FRAME * CHANNELS);
    for n in 0..blocks {
        for (i, sample) in floats.iter_mut().enumerate() {
            state = state.wrapping_mul(1664525).wrapping_add(1013904223);
            let noise = ((state >> 16) as f32 / 32768.0 - 1.0) * 0.02;
            *sample = 0.2 * ((n * FRAME + i / 2) as f32 * 0.0575).sin() + noise;
        }
        let t = Instant::now();
        pcm.clear();
        f32_to_i16(&floats, &mut pcm);
        if let Ok(len) = encoder.encode(&pcm, &mut packet) {
            bytes += len;
        }
        stats.push(t.elapsed().as_secs_f64() * 1000.0);
    }
    let wall = started.elapsed().as_secs_f64();
    let encode_total_ms: f64 = {
        // the Stats type reports percentiles; the mean times the count is the total work
        let json = stats.json();
        let mean: f64 = json.split("\"mean\":").nth(1).and_then(|r| r.split([',', '}']).next()).and_then(|v| v.parse().ok()).unwrap_or(0.0);
        mean * stats.len() as f64
    };
    println!(
        r#"{{"audio_seconds":{seconds},"packets":{blocks},"mean_packet_bytes":{:.1},"convert_encode_ms":{},"realtime_cpu_percent_of_one_core":{:.3},"wall_seconds":{:.3}}}"#,
        bytes as f64 / blocks.max(1) as f64,
        stats.json(),
        encode_total_ms / 1000.0 / seconds * 100.0,
        wall
    );
    0
}
