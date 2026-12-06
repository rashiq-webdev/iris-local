//! Protocol and guard tests that start the real jarvis-audio executable. The guard tests need no sound card. The stream test
//! uses the default output and skips itself (with a message) where there is none.

use std::io::{Read, Write};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

const EXE: &str = env!("CARGO_BIN_EXE_jarvis-audio");

fn read_record(out: &mut impl Read) -> Option<Vec<u8>> {
    let mut len = [0u8; 4];
    out.read_exact(&mut len).ok()?;
    let len = u32::from_be_bytes(len) as usize;
    assert!(len <= 8192, "record over the supervisor's limit");
    let mut data = vec![0u8; len];
    out.read_exact(&mut data).ok()?;
    Some(data)
}

fn run(args: &[&str]) -> (Option<i32>, String) {
    let child = Command::new(EXE).args(args).stdin(Stdio::piped()).stdout(Stdio::piped()).stderr(Stdio::null()).spawn().unwrap();
    let out = child.wait_with_output().unwrap();
    (out.status.code(), String::from_utf8_lossy(&out.stdout).into_owned())
}

#[test]
fn info_reports_the_capability_table_the_supervisor_checks() {
    let (code, text) = run(&["info"]);
    assert_eq!(code, Some(0));
    for part in [r#""protocol":1"#, r#""codec":"opus""#, r#""sampleRate":48000"#, r#""channels":2"#, r#""samples":960"#, r#""loopback""#] {
        assert!(text.contains(part), "{part} missing from {text}");
    }
}

#[cfg(not(feature = "mic"))]
#[test]
fn the_microphone_is_not_in_the_default_build() {
    let (code, text) = run(&["worker", "mic", "--parent-pid", &std::process::id().to_string()]);
    assert_eq!(code, Some(2));
    assert!(text.contains("not built"), "{text}");
    let (_, info) = run(&["info"]);
    assert!(!info.contains(r#""mic""#), "{info}");
}

#[cfg(feature = "mic")]
#[test]
fn the_microphone_will_not_start_without_a_notice_owner() {
    let (code, text) = run(&["worker", "mic"]);
    assert_eq!(code, Some(21), "no parent PID, no microphone");
    assert!(text.contains("notice"), "{text}");
}

#[test]
fn a_parent_that_is_not_running_refuses_both_modes() {
    // PID 0 (the idle process) cannot be opened with SYNCHRONIZE; a huge PID does not exist.
    let modes: &[&str] = if cfg!(feature = "mic") { &["loopback", "mic"] } else { &["loopback"] };
    for mode in modes.iter().copied() {
        let (code, text) = run(&["worker", mode, "--parent-pid", "4294967295"]);
        assert_eq!(code, Some(21), "{mode}: {text}");
        assert!(text.contains("error"), "{text}");
    }
}

#[test]
fn hostile_arguments_are_refused_without_opening_any_device() {
    for args in [&["worker"][..], &["worker", "camera"], &["worker", "loopback", "--parent-pid", "x"], &["worker", "loopback", "--bogus", "1"], &["worker", "loopback", "--limit-seconds"]] {
        let (code, text) = run(args);
        assert_eq!(code, Some(2), "{args:?}");
        assert!(text.contains("error"), "{text}");
        assert!(text.len() < 200);
    }
}

#[test]
fn loopback_speaks_the_pull_protocol_and_stops_when_the_request_pipe_closes() {
    let mut child = Command::new(EXE)
        .args(["worker", "loopback", "--parent-pid", &std::process::id().to_string(), "--limit-seconds", "30"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = child.stdout.take().unwrap();
    let hello = String::from_utf8(read_record(&mut stdout).expect("a hello")).unwrap();
    if hello.contains("error") {
        eprintln!("skipped: no default audio output here ({hello})");
        let _ = child.wait();
        return;
    }
    assert!(hello.contains(r#""codec":"opus""#) && hello.contains(r#""samples":960"#), "{hello}");
    // Each "N" earns exactly one record: a packet (4-byte sequence + Opus) or, after ~100 ms of silence, an empty record.
    let started = Instant::now();
    for _ in 0..5 {
        stdin.write_all(b"N").unwrap();
        stdin.flush().unwrap();
        let record = read_record(&mut stdout).expect("a record per request");
        assert!(record.is_empty() || record.len() > 4, "a packet is a sequence number plus Opus data");
    }
    assert!(started.elapsed() < Duration::from_secs(5));
    drop(stdin); // the supervisor closing the pipe is the stop signal
    let status = child.wait().unwrap();
    assert_eq!(status.code(), Some(20));
}

#[test]
fn a_byte_other_than_n_ends_the_session() {
    let mut child = Command::new(EXE)
        .args(["worker", "loopback", "--parent-pid", &std::process::id().to_string()])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let mut stdin = child.stdin.take().unwrap();
    let mut stdout = child.stdout.take().unwrap();
    let hello = String::from_utf8(read_record(&mut stdout).expect("a hello")).unwrap();
    if hello.contains("error") {
        eprintln!("skipped: no default audio output here");
        let _ = child.wait();
        return;
    }
    stdin.write_all(b"X").unwrap();
    stdin.flush().unwrap();
    assert_eq!(child.wait().unwrap().code(), Some(20));
}

#[test]
fn the_time_limit_is_enforced_by_the_worker_itself() {
    let mut child = Command::new(EXE)
        .args(["worker", "loopback", "--parent-pid", &std::process::id().to_string(), "--limit-seconds", "1"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .unwrap();
    let _stdin = child.stdin.take().unwrap();
    let mut stdout = child.stdout.take().unwrap();
    let hello = String::from_utf8(read_record(&mut stdout).expect("a hello")).unwrap();
    if hello.contains("error") {
        eprintln!("skipped: no default audio output here");
        let _ = child.wait();
        return;
    }
    let started = Instant::now();
    let status = child.wait().unwrap();
    assert_eq!(status.code(), Some(22), "ends by itself with the time-limit code");
    assert!(started.elapsed() < Duration::from_secs(4));
}
