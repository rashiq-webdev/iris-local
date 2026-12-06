//! Protocol tests that start the real worker executable. The hostile-input and exit tests need no display; the frame
//! test needs Desktop Duplication and a hardware encoder and skips itself (with a message) where they are unavailable.

use std::io::{Read, Write};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::time::{Duration, Instant};

struct Worker {
    child: Child,
    stdin: Option<ChildStdin>,
    stdout: ChildStdout,
}

struct Message {
    header: String,
    payload: Vec<u8>,
}

impl Message {
    fn kind(&self) -> &str {
        let at = self.header.find("\"type\":\"").expect("a type") + 8;
        &self.header[at..at + self.header[at..].find('"').unwrap()]
    }
    fn number(&self, name: &str) -> Option<u64> {
        let key = format!("\"{name}\":");
        let at = self.header.find(&key)? + key.len();
        let digits: String = self.header[at..].chars().take_while(|c| c.is_ascii_digit()).collect();
        digits.parse().ok()
    }
    fn flag(&self, name: &str) -> bool {
        self.header.contains(&format!("\"{name}\":true"))
    }
}

impl Worker {
    fn start(args: &[&str]) -> Worker {
        let mut child = Command::new(env!("CARGO_BIN_EXE_jarvis-video"))
            .arg("worker")
            .args(args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .expect("start the worker");
        let stdin = child.stdin.take();
        let stdout = child.stdout.take().unwrap();
        Worker { child, stdin, stdout }
    }

    fn send(&mut self, line: &str) {
        let stdin = self.stdin.as_mut().expect("stdin open");
        stdin.write_all(line.as_bytes()).unwrap();
        stdin.flush().unwrap();
    }

    fn read(&mut self) -> Message {
        let mut len = [0u8; 4];
        self.stdout.read_exact(&mut len).expect("a message length");
        let mut header = vec![0u8; u32::from_be_bytes(len) as usize];
        self.stdout.read_exact(&mut header).unwrap();
        let header = String::from_utf8(header).unwrap();
        let mut message = Message { header, payload: Vec::new() };
        let size = message.number("size").expect("a size") as usize;
        message.payload = vec![0u8; size];
        self.stdout.read_exact(&mut message.payload).unwrap();
        message
    }

    fn next(&mut self, key: bool) -> Message {
        self.send(&format!("{{\"op\": \"next\", \"key\": {key}}}\n"));
        self.read()
    }

    /// The exit code, waiting at most `limit`.
    fn exit_within(&mut self, limit: Duration) -> Option<i32> {
        let end = Instant::now() + limit;
        while Instant::now() < end {
            if let Some(status) = self.child.try_wait().unwrap() {
                return Some(status.code().unwrap_or(-1));
            }
            std::thread::sleep(Duration::from_millis(10));
        }
        None
    }
}

impl Drop for Worker {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

#[test]
fn stdin_end_of_file_exits_within_two_seconds() {
    let mut worker = Worker::start(&["0", "low"]);
    drop(worker.stdin.take());
    let started = Instant::now();
    assert_eq!(worker.exit_within(Duration::from_secs(2)), Some(0), "the worker did not exit on EOF");
    assert!(started.elapsed() < Duration::from_secs(2));
}

#[test]
fn stop_exits_cleanly() {
    let mut worker = Worker::start(&["0", "low"]);
    worker.send("{\"op\": \"stop\"}\n");
    assert_eq!(worker.exit_within(Duration::from_secs(2)), Some(0));
}

#[test]
fn malformed_input_is_an_error_message_then_exit() {
    let hostile: Vec<(&str, Vec<u8>)> = vec![
        ("not json", b"hello\n".to_vec()),
        ("unknown op", b"{\"op\": \"reboot\"}\n".to_vec()),
        ("bad key type", b"{\"op\": \"next\", \"key\": \"yes\"}\n".to_vec()),
        ("unknown profile", b"{\"op\": \"profile\", \"name\": \"ultra\"}\n".to_vec()),
        ("oversized line", [vec![b'x'; 5000], vec![b'\n']].concat()),
        ("nested input", [b"{\"op\": \"next\", \"x\": ".to_vec(), vec![b'['; 3000], vec![b'\n']].concat()),
        ("invalid UTF-8", vec![0xff, 0xfe, b'\n']),
    ];
    for (name, bytes) in hostile {
        let mut worker = Worker::start(&["0", "low"]);
        let stdin = worker.stdin.as_mut().unwrap();
        let _ = stdin.write_all(&bytes).and_then(|_| stdin.flush());
        let reply = worker.read();
        assert_eq!(reply.kind(), "error", "{name}: {}", reply.header);
        assert!(reply.header.contains("bad request"), "{name}: {}", reply.header);
        let code = worker.exit_within(Duration::from_secs(2));
        assert!(matches!(code, Some(c) if c != 0), "{name}: exit {code:?}");
    }
}

#[test]
fn bad_arguments_are_refused() {
    for args in [vec!["0", "ultra"], vec!["x", "low"], vec!["0", "low", "--bogus"]] {
        let status = Command::new(env!("CARGO_BIN_EXE_jarvis-video")).arg("worker").args(&args).stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null()).status().unwrap();
        assert_eq!(status.code(), Some(2), "{args:?}");
    }
}

#[test]
fn a_vanished_parent_ends_the_worker() {
    // A throw-away parent process: the worker watches it and must leave when it ends.
    let mut parent = Command::new("cmd").args(["/c", "ping", "-n", "30", "127.0.0.1"]).stdout(Stdio::null()).spawn().unwrap();
    let mut worker = Worker::start(&["0", "low", "--parent-pid", &parent.id().to_string()]);
    assert_eq!(worker.exit_within(Duration::from_millis(700)), None, "left while its parent was alive");
    parent.kill().unwrap();
    let _ = parent.wait();
    assert!(worker.exit_within(Duration::from_secs(3)).is_some(), "still running after its parent ended");
}

#[test]
fn real_screen_frames_idle_keyframes_and_profile_changes() {
    let mut worker = Worker::start(&["0", "balanced"]);
    // The first replies may be reopen notices (capture refused: a secure desktop, no display, no encoder).
    let mut first = worker.next(true);
    let mut reopens = 0;
    while first.kind() == "idle" && first.flag("reopen") && reopens < 2 {
        reopens += 1;
        first = worker.next(true);
    }
    if first.kind() != "frame" {
        println!("SKIPPED: no usable Desktop Duplication / hardware encoder here: {}", first.header);
        return;
    }
    assert!(first.flag("key"), "the first frame is a keyframe: {}", first.header);
    assert!(first.header.contains("\"codec\":\"avc1."), "{}", first.header);
    assert!(first.header.contains("\"capture\":\"dxgi\""));
    assert!(first.payload.starts_with(&[0, 0, 0, 1]) || first.payload.starts_with(&[0, 0, 1]), "Annex B");
    assert!(first.payload.len() > 100);
    let (w0, h0) = (first.number("w").unwrap(), first.number("h").unwrap());

    // An unchanged desktop is answered with idle (the real desktop may change now and then: accept one within ~6 s).
    let mut idle = None;
    for _ in 0..200 {
        let reply = worker.next(false);
        if reply.kind() == "idle" {
            idle = Some(reply);
            break;
        }
        assert_eq!(reply.kind(), "frame", "{}", reply.header);
    }
    let idle = idle.expect("an unchanged desktop never produced idle");
    assert!(!idle.header.contains("\"reopen\""));
    assert!(idle.payload.is_empty());

    // A forced key request re-encodes the last picture even though nothing changed.
    let forced = worker.next(true);
    assert_eq!(forced.kind(), "frame", "{}", forced.header);
    assert!(forced.flag("key") && forced.header.contains("\"codec\":\"avc1."), "{}", forced.header);

    // A profile change: the next frame is a keyframe at the new size.
    worker.send("{\"op\": \"profile\", \"name\": \"low\"}\n");
    let low = worker.next(false);
    assert_eq!(low.kind(), "frame", "{}", low.header);
    assert!(low.flag("key"), "{}", low.header);
    let (w1, h1) = (low.number("w").unwrap(), low.number("h").unwrap());
    assert!(w1.max(h1) <= 1280 && (w1, h1) != (w0, h0) || w0.max(h0) <= 1280, "low is {w1}x{h1}, balanced was {w0}x{h0}");

    drop(worker.stdin.take());
    assert!(worker.exit_within(Duration::from_secs(2)).is_some(), "no exit on EOF after streaming");
}

#[test]
fn thirty_seconds_without_a_request_ends_the_worker() {
    let mut worker = Worker::start(&["0", "low"]); // stdin stays open and silent
    assert_eq!(worker.exit_within(Duration::from_secs(27)), None, "left before the 30 s limit");
    assert_eq!(worker.exit_within(Duration::from_secs(8)), Some(4), "still running 35 s after its last request");
}

#[test]
fn two_workers_can_duplicate_the_same_output_at_once() {
    let mut a = Worker::start(&["0", "low"]);
    let mut b = Worker::start(&["0", "low"]);
    let (fa, fb) = (a.next(true), b.next(true));
    if fa.kind() != "frame" || fb.kind() != "frame" {
        println!("SKIPPED: two concurrent duplications are not available here: {} / {}", fa.header, fb.header);
        return;
    }
    assert!(fa.flag("key") && fb.flag("key"));
}

/// Opening and releasing the hardware encoder over and over (what every profile change does) must not leave kernel
/// handles behind: ActivateObject did (three per call, 2026-12-06), creating the MFT from its CLSID does not. The first
/// cycles load the driver (a one-time rise); the count between cycle 40 and cycle 100 must stay flat.
#[test]
fn reopening_the_encoder_does_not_leak_handles() {
    let out = Command::new(env!("CARGO_BIN_EXE_jarvis-video")).args(["open-soak", "100", "encoder"]).output().expect("run open-soak");
    let text = String::from_utf8_lossy(&out.stdout);
    if !out.status.success() {
        println!("SKIPPED: no usable Direct3D device / hardware encoder here: {}", String::from_utf8_lossy(&out.stderr));
        return;
    }
    let at = |cycle: u32| -> i64 {
        let key = format!("cycle {cycle} handles +");
        let from = text.find(&key).unwrap_or_else(|| panic!("no '{key}' in {text}")) + key.len();
        text[from..].lines().next().unwrap().trim().parse().unwrap()
    };
    let growth = at(100) - at(40);
    assert!(growth <= 4, "{growth} handles leaked over 60 encoder reopenings: {text}");
}
