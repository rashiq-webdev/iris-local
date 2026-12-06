//! GPU-resident capture-to-H.264 proof of concept.
//!
//!     jarvis-video bench [--seconds 8] [--monitor 0] [--bitrate 12000000] [--fps 60] [--longest 1920]
//!                        [--rc cbr|vbr] [--out file.h264] [--force-key-every N] [--sync-convert]
//!
//! Pipeline: DXGI Desktop Duplication (BGRA texture) -> ID3D11VideoProcessor (GPU, into an NV12 texture on the same
//! device) -> Media Foundation hardware H.264 MFT fed with that texture -> Annex B bytes in CPU memory. Only the
//! compressed bitstream crosses to the CPU. Nothing is sent anywhere; with --out the stream is written to a file.
//! Secure desktops are never captured: if DuplicateOutput or AcquireNextFrame is refused, the program stops.
//!
//! The process's own CPU and memory are read at the end with GetProcessTimes / GetProcessMemoryInfo (CPU % is
//! cpu-seconds of the capture loop divided by its wall seconds, so 100 = one full core).

mod encoder;
mod gpu;
mod logic;
mod monitor;
mod overlay;
mod pointer;
mod worker;

use std::io::Write;
use std::time::{Duration, Instant};

use jarvis_common::Stats;
use windows::Win32::Foundation::FILETIME;
use windows::Win32::System::ProcessStatus::{GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS};
use windows::Win32::System::Threading::{GetCurrentProcess, GetProcessTimes};

use encoder::{Encoder, EncoderConfig, RateControl};
use gpu::{Acquired, Gpu};
use logic::{json_string, parse_annexb, Pacer};

struct Options {
    seconds: f64,
    monitor: u32,
    bitrate: u32,
    fps: u32,
    longest: u32,
    rate_control: RateControl,
    out: Option<String>,
    force_key_every: u64,
    sync_convert: bool,
    timer_1ms: bool,
}

/// Subcommands other than `bench`: `worker` (the supervised worker), `profiles` and `sizes` (data for the Python tests).
fn other_command() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("worker") => match worker::parse_args(&args[1..]) {
            Ok(parsed) => std::process::exit(worker::run(parsed)),
            Err(message) => {
                eprintln!("{message}
usage: jarvis-video worker <monitor> <profile> [--identify-output] [--parent-pid N]");
                std::process::exit(2);
            }
        },
        Some("display-info") => {
            monitor::set_dpi_aware();
            match monitor::describe() {
                Ok(json) => println!("{json}"),
                Err(message) => {
                    eprintln!("{message}");
                    std::process::exit(1);
                }
            }
            std::process::exit(0);
        }
        Some("open-soak") => std::process::exit(worker::open_soak(&args[1..])),
        Some("profiles") => {
            let rows: Vec<String> = logic::PROFILES.iter().map(|p| format!("\"{}\":[{},{},{}]", p.name, p.longest, p.fps, p.bitrate)).collect();
            println!("{{{}}}", rows.join(","));
            std::process::exit(0);
        }
        Some("sizes") => {
            // jarvis-video sizes W,H,LONGEST ... -> [[w,h],...]
            let mut rows = Vec::new();
            for spec in &args[1..] {
                let n: Vec<u32> = spec.split(',').filter_map(|v| v.parse().ok()).collect();
                if n.len() != 3 || n.iter().any(|v| *v == 0) {
                    eprintln!("sizes needs W,H,LONGEST triples");
                    std::process::exit(2);
                }
                let (w, h) = logic::scaled_size(n[0], n[1], n[2]);
                rows.push(format!("[{w},{h}]"));
            }
            println!("[{}]", rows.join(","));
            std::process::exit(0);
        }
        _ => {}
    }
}

fn parse() -> Result<Options, String> {
    other_command();
    if std::env::args().nth(1).as_deref() == Some("list-encoders") {
        encoder::startup()?;
        for line in encoder::list_hardware_encoders()? {
            println!("{line}");
        }
        std::process::exit(0);
    }
    let mut args = std::env::args().skip(1);
    let usage = "usage: jarvis-video bench [--seconds N] [--monitor N] [--bitrate BPS] [--fps N] [--longest PX] [--rc cbr|vbr] [--out file.h264] [--force-key-every N] [--sync-convert] [--timer-1ms]";
    if args.next().as_deref() != Some("bench") {
        return Err(usage.into());
    }
    let mut o = Options { seconds: 8.0, monitor: 0, bitrate: 12_000_000, fps: 60, longest: 1920, rate_control: RateControl::Cbr, out: None, force_key_every: 0, sync_convert: false, timer_1ms: false };
    while let Some(flag) = args.next() {
        let mut value = |name: &str| args.next().ok_or(format!("{name} needs a value"));
        match flag.as_str() {
            "--seconds" => o.seconds = value("--seconds")?.parse().ok().filter(|v: &f64| v.is_finite() && *v > 0.0 && *v <= 600.0).ok_or("--seconds needs a number from 0 to 600")?,
            "--monitor" => o.monitor = value("--monitor")?.parse().map_err(|_| "--monitor needs a number")?,
            "--bitrate" => o.bitrate = value("--bitrate")?.parse().ok().filter(|v: &u32| (100_000..=100_000_000).contains(v)).ok_or("--bitrate needs bits per second from 100000 to 100000000")?,
            "--fps" => o.fps = value("--fps")?.parse().ok().filter(|v: &u32| (1..=240).contains(v)).ok_or("--fps needs a number from 1 to 240")?,
            "--longest" => o.longest = value("--longest")?.parse().ok().filter(|v: &u32| (160..=7680).contains(v)).ok_or("--longest needs pixels from 160 to 7680")?,
            "--rc" => {
                o.rate_control = match value("--rc")?.as_str() {
                    "cbr" => RateControl::Cbr,
                    "vbr" => RateControl::CappedVbr,
                    _ => return Err("--rc is cbr or vbr".into()),
                }
            }
            "--out" => o.out = Some(value("--out")?),
            "--force-key-every" => o.force_key_every = value("--force-key-every")?.parse().map_err(|_| "--force-key-every needs a number")?,
            "--sync-convert" => o.sync_convert = true,
            "--timer-1ms" => o.timer_1ms = true,
            other => return Err(format!("unknown option {other}\n{usage}")),
        }
    }
    Ok(o)
}

fn ms(since: Instant) -> f64 {
    since.elapsed().as_secs_f64() * 1000.0
}

fn filetime_seconds(t: FILETIME) -> f64 {
    ((t.dwHighDateTime as u64) << 32 | t.dwLowDateTime as u64) as f64 / 1e7
}

/// This process's user + kernel CPU seconds so far.
fn cpu_seconds() -> f64 {
    let (mut created, mut exited, mut kernel, mut user) = (FILETIME::default(), FILETIME::default(), FILETIME::default(), FILETIME::default());
    // SAFETY: GetCurrentProcess is a pseudo-handle that needs no closing; the four out-pointers are locals.
    let ok = unsafe { GetProcessTimes(GetCurrentProcess(), &mut created, &mut exited, &mut kernel, &mut user) };
    if ok.is_err() {
        return f64::NAN;
    }
    filetime_seconds(kernel) + filetime_seconds(user)
}

/// (working set MB now, peak working set MB).
fn memory_mb() -> (f64, f64) {
    let mut counters = PROCESS_MEMORY_COUNTERS { cb: std::mem::size_of::<PROCESS_MEMORY_COUNTERS>() as u32, ..Default::default() };
    // SAFETY: `counters.cb` holds the struct's size as the API requires; the pointer is to a local.
    let ok = unsafe { GetProcessMemoryInfo(GetCurrentProcess(), &mut counters, counters.cb) };
    if ok.is_err() {
        return (f64::NAN, f64::NAN);
    }
    (counters.WorkingSetSize as f64 / 1048576.0, counters.PeakWorkingSetSize as f64 / 1048576.0)
}

fn run(o: &Options) -> Result<String, String> {
    if o.timer_1ms {
        // SAFETY: timeBeginPeriod only raises this process's timer resolution request; it takes a plain integer.
        unsafe {
            windows::Win32::Media::timeBeginPeriod(1);
        }
    }
    encoder::startup()?;
    let (mut gpu, mut pipeline) = Gpu::open(o.monitor, o.longest, o.fps)?;
    let config = EncoderConfig { width: pipeline.target.0, height: pipeline.target.1, fps: o.fps, bitrate: o.bitrate, max_bitrate: o.bitrate, rate_control: o.rate_control };
    let mut rejected = Vec::new();
    let mut encoder = Encoder::open(&gpu.device, &config, &mut rejected)?;
    let mut file = match &o.out {
        Some(path) => Some(std::io::BufWriter::new(std::fs::File::create(path).map_err(|e| format!("cannot create {path}: {e}"))?)),
        None => None,
    };

    let (mut wait, mut convert, mut submit, mut output, mut total) = (Stats::default(), Stats::default(), Stats::default(), Stats::default(), Stats::default());
    let (mut frames, mut timeouts, mut skipped_pacing, mut bytes) = (0u64, 0u64, 0u64, 0u64);
    let (mut keyframes, mut self_contained_keys, mut first_is_self_contained_key) = (0u64, 0u64, false);
    let mut key_positions: Vec<u64> = Vec::new();
    let mut forced_requested = 0u64;
    let mut forced_honoured = 0u64;
    let mut frame_bytes = Stats::default();
    let mut packet: Vec<u8> = Vec::with_capacity(1 << 20);
    let mut pacer = Pacer::new(o.fps as f64);
    let frame_duration = 10_000_000i64 / o.fps as i64;

    let cpu_start = cpu_seconds();
    let began = Instant::now();
    let end = began + Duration::from_secs_f64(o.seconds);
    // Watchdog: a hung MFT event wait must not hang the run forever.
    let limit = o.seconds + 20.0;
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_secs_f64(limit));
        eprintln!("watchdog: the pipeline made no progress for {limit:.0} s; exiting");
        std::process::exit(3);
    });

    let mut force_pending_at: Option<u64> = None; // index of the frame that carried a forced-key request
    while Instant::now() < end {
        let waiting = Instant::now();
        let frame = match gpu.acquire(50)? {
            Acquired::Timeout => {
                timeouts += 1;
                continue;
            }
            Acquired::Frame(frame) => frame,
        };
        let got = Instant::now();
        wait.push((got - waiting).as_secs_f64() * 1000.0);
        if frame.info.LastPresentTime == 0 {
            gpu.release(); // only the mouse moved
            continue;
        }
        if !pacer.take(began.elapsed().as_secs_f64()) {
            skipped_pacing += 1;
            gpu.release();
            continue;
        }

        let t = Instant::now();
        let converted = gpu.convert(&mut pipeline, &frame.texture, o.sync_convert);
        gpu.release();
        let converted = converted?;
        convert.push(ms(t));

        if o.force_key_every > 0 && frames > 0 && frames % o.force_key_every == 0 {
            forced_requested += 1;
            if encoder.force_key() {
                force_pending_at = Some(frames);
            }
        }
        let t = Instant::now();
        let pts = began.elapsed().as_nanos() as i64 / 100;
        encoder.submit(&converted, pts, frame_duration)?;
        submit.push(ms(t));

        let t = Instant::now();
        packet.clear();
        encoder.receive(&mut packet)?;
        output.push(ms(t));
        total.push(ms(got));

        let unit = parse_annexb(&packet);
        if frames == 0 {
            first_is_self_contained_key = unit.is_self_contained_key();
        }
        if unit.is_idr() {
            keyframes += 1;
            key_positions.push(frames);
            if unit.is_self_contained_key() {
                self_contained_keys += 1;
            }
            if force_pending_at == Some(frames) {
                forced_honoured += 1;
            }
        }
        force_pending_at = None;
        bytes += packet.len() as u64;
        frame_bytes.push(packet.len() as f64);
        if let Some(file) = file.as_mut() {
            file.write_all(&packet).map_err(|e| format!("writing the output file: {e}"))?;
        }
        frames += 1;
    }
    let seconds = began.elapsed().as_secs_f64();
    let cpu_used = cpu_seconds() - cpu_start;
    if let Some(mut file) = file {
        file.flush().map_err(|e| format!("flushing the output file: {e}"))?;
    }
    let (working_set, peak) = memory_mb();
    let keys_json: Vec<String> = key_positions.iter().take(64).map(|k| k.to_string()).collect();
    let settings: Vec<String> = encoder.settings.iter().map(|s| json_string(s)).collect();
    let rejected: Vec<String> = rejected.iter().map(|s| json_string(s)).collect();
    Ok(format!(
        r#"{{"worker":"rust-gpu-resident-dxgi-vp-mft","adapter":{adapter},"encoder":{{"name":{name},"hardware":{hardware},"async_mft":{asynchronous},"rate_control":"{rc}","codec_api":[{settings}],"rejected_candidates":[{rejected}]}},"source":[{sw},{sh}],"width":{w},"height":{h},"monitor":{monitor},"target_fps":{fps},"target_bitrate":{bitrate},"sync_convert":{sync},"timer_1ms":{timer},"seconds":{seconds:.2},"frames":{frames},"fps":{achieved:.2},"timeouts":{timeouts},"skipped_for_pacing":{skipped},"bytes_total":{bytes},"bytes_per_frame":{bpf:.0},"bitrate_bps":{bps:.0},"frame_bytes":{frame_bytes_json},"keyframes":{keyframes},"self_contained_keyframes":{self_contained},"first_frame_is_self_contained_key":{first},"force_key_every":{every},"forced_requested":{forced_req},"forced_honoured":{forced_ok},"key_frame_indices":[{keys}],"ms":{{"wait_for_new_frame":{wait},"convert":{convert},"encode_submit":{submit},"encode_output":{output},"pipeline_work":{total}}},"process":{{"cpu_seconds":{cpu:.3},"cpu_percent_of_one_core":{pct:.1},"working_set_mb":{ws:.1},"peak_working_set_mb":{peak:.1}}}}}"#,
        adapter = json_string(&gpu.adapter_name),
        name = json_string(&encoder.name),
        hardware = encoder.hardware,
        asynchronous = encoder.asynchronous,
        rc = if o.rate_control == RateControl::Cbr { "cbr" } else { "capped-vbr" },
        settings = settings.join(","),
        rejected = rejected.join(","),
        sw = gpu.source.0,
        sh = gpu.source.1,
        w = pipeline.target.0,
        h = pipeline.target.1,
        monitor = o.monitor,
        fps = o.fps,
        bitrate = o.bitrate,
        sync = o.sync_convert,
        timer = o.timer_1ms,
        achieved = frames as f64 / seconds,
        skipped = skipped_pacing,
        bpf = bytes as f64 / frames.max(1) as f64,
        bps = bytes as f64 * 8.0 / seconds,
        keyframes = keyframes,
        self_contained = self_contained_keys,
        first = first_is_self_contained_key,
        every = o.force_key_every,
        forced_req = forced_requested,
        forced_ok = forced_honoured,
        keys = keys_json.join(","),
        frame_bytes_json = frame_bytes.json(),
        wait = wait.json(),
        convert = convert.json(),
        submit = submit.json(),
        output = output.json(),
        total = total.json(),
        cpu = cpu_used,
        pct = cpu_used / seconds * 100.0,
        ws = working_set,
        peak = peak,
    ))
}

fn main() {
    let options = match parse() {
        Ok(options) => options,
        Err(message) => {
            eprintln!("{message}");
            std::process::exit(2);
        }
    };
    match run(&options) {
        Ok(json) => println!("{json}"),
        Err(message) => {
            eprintln!("{message}");
            std::process::exit(1);
        }
    }
}
