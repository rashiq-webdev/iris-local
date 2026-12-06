//! Phase 6 security review: hostile first lines on the worker's stdin. Every case is refused by the request parser before
//! any capture opens (no display, encoder or screen is touched), so these run anywhere. Each case must produce exactly
//! one well-formed `error` message, then end of output, then exit code 2: a parser panic (`panic = "abort"` in release,
//! an unwinding panic in the test build) shows up as a missing message or a different exit code.

use std::io::{Read, Write};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

/// Send `bytes`, keep stdin open (a refusal must not depend on EOF), and return (messages, exit code).
fn run(bytes: &[u8], close_stdin: bool) -> (Vec<String>, Option<i32>) {
    let mut child = Command::new(env!("CARGO_BIN_EXE_jarvis-video"))
        .args(["worker", "0", "low"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("start the worker");
    let mut stdin = child.stdin.take().unwrap();
    let _ = stdin.write_all(bytes).and_then(|_| stdin.flush());
    if close_stdin {
        drop(stdin);
    } else {
        std::mem::forget(stdin); // keep the pipe open until the child is gone
    }
    let end = Instant::now() + Duration::from_secs(5);
    let code = loop {
        if let Some(status) = child.try_wait().unwrap() {
            break status.code();
        }
        if Instant::now() > end {
            let _ = child.kill();
            let _ = child.wait();
            return (vec!["TIMEOUT".into()], None);
        }
        std::thread::sleep(Duration::from_millis(10));
    };
    let mut raw = Vec::new();
    child.stdout.take().unwrap().read_to_end(&mut raw).unwrap();
    let mut messages = Vec::new();
    let mut at = 0;
    while at < raw.len() {
        assert!(raw.len() - at >= 4, "a truncated length prefix");
        let len = u32::from_be_bytes(raw[at..at + 4].try_into().unwrap()) as usize;
        assert!(len > 0 && len <= 64 * 1024, "a bad header length {len}");
        let header = String::from_utf8(raw[at + 4..at + 4 + len].to_vec()).expect("a UTF-8 header");
        at += 4 + len;
        let size: usize = header.rsplit("\"size\":").next().unwrap().trim_end_matches('}').parse().expect("a size at the end of the header");
        at += size;
        messages.push(header);
    }
    (messages, code)
}

fn refused(name: &str, bytes: &[u8], close_stdin: bool, contains: &str) {
    let (messages, code) = run(bytes, close_stdin);
    assert_eq!(messages.len(), 1, "{name}: expected exactly one message, got {messages:?}");
    assert!(messages[0].starts_with("{\"type\":\"error\",\"message\":\"bad request: "), "{name}: {}", messages[0]);
    assert!(messages[0].contains(contains), "{name}: wanted {contains:?} in {}", messages[0]);
    assert_eq!(code, Some(2), "{name}: exit code");
}

#[test]
fn structurally_hostile_lines_are_refused_once_with_exit_2() {
    let long_key = format!("{{\"{}\": 1}}\n", "k".repeat(300));
    let seventeen = format!("{{{}}}\n", (0..17).map(|i| format!("\"f{i}\": 1")).collect::<Vec<_>>().join(","));
    let cases: Vec<(&str, Vec<u8>, &str)> = vec![
        ("empty line", b"\n".to_vec(), "must be a JSON object"),
        ("whitespace only", b"   \t \n".to_vec(), "must be a JSON object"),
        ("array", b"[1,2]\n".to_vec(), "must be a JSON object"),
        ("bare number", b"7\n".to_vec(), "must be a JSON object"),
        ("NUL byte", b"{\"op\":\0\"next\"}\n".to_vec(), "bad value"),
        ("NUL as the whole line", b"\0\n".to_vec(), "must be a JSON object"),
        ("control character in a string", b"{\"op\":\"ne\x01xt\"}\n".to_vec(), "control character"),
        ("raw newline cannot hide in a string", b"{\"op\":\"ne\nxt\"}\n".to_vec(), "unterminated"),
        ("duplicate keys", b"{\"op\":\"next\",\"op\":\"stop\"}\n".to_vec(), "duplicate field"),
        ("two objects with a bare CR between", b"{\"op\":\"stop\"}\r{\"op\":\"stop\"}\n".to_vec(), "text after the request"),
        ("text after the object", b"{\"op\":\"stop\"} x\n".to_vec(), "text after the request"),
        ("number 1e999", b"{\"op\":\"next\",\"n\":1e999}\n".to_vec(), "bad number"),
        ("number with only signs", b"{\"op\":\"next\",\"n\":-+-}\n".to_vec(), "bad number"),
        ("lone surrogate escape", b"{\"op\":\"\\ud800\"}\n".to_vec(), "unsupported"),
        ("short unicode escape", b"{\"op\":\"\\u12\"}\n".to_vec(), "bad"),
        ("unknown escape", b"{\"op\":\"\\q\"}\n".to_vec(), "bad escape"),
        ("unterminated escape", b"{\"op\":\"\\".to_vec(), "unterminated"),
        ("missing colon", b"{\"op\" \"next\"}\n".to_vec(), "expected ':'"),
        ("unterminated object", b"{\"op\":\"next\"".to_vec(), "expected ',' or '}'"),
        ("bad literal", b"{\"op\":nope}\n".to_vec(), "bad value"),
        ("nested object value", b"{\"op\":\"next\",\"x\":{}}\n".to_vec(), "nested"),
        ("string over 256 bytes (ASCII)", format!("{{\"op\":\"{}\"}}\n", "a".repeat(257)).into_bytes(), "string too long"),
        ("string over 256 bytes (multibyte)", format!("{{\"op\":\"{}\"}}\n", "\u{e9}".repeat(129)).into_bytes(), "string too long"),
        ("key over 256 bytes", long_key.into_bytes(), "string too long"),
        ("17 fields", seventeen.into_bytes(), "too many fields"),
        ("unknown op", b"{\"op\":\"shell\"}\n".to_vec(), "unknown op"),
        ("op is not a string", b"{\"op\":1}\n".to_vec(), "has no "),
        ("op missing", b"{\"key\":true}\n".to_vec(), "has no "),
        ("profile without a name", b"{\"op\":\"profile\"}\n".to_vec(), "needs a "),
        ("profile name of the wrong type", b"{\"op\":\"profile\",\"name\":5}\n".to_vec(), "needs a "),
        ("key as a number", b"{\"op\":\"next\",\"key\":1}\n".to_vec(), "must be true or false"),
        ("UTF-8 byte order mark", b"\xef\xbb\xbf{\"op\":\"stop\"}\n".to_vec(), "must be a JSON object"),
    ];
    for (name, bytes, contains) in cases {
        // Keep stdin open for the ones that end with a newline: a refusal must not wait for end of input.
        let close = !bytes.ends_with(b"\n");
        refused(name, &bytes, close, contains);
    }
}

#[test]
fn the_line_cap_is_4096_bytes_and_a_longer_line_is_refused_without_a_newline() {
    // exactly 4096 bytes before the newline is a parse error (not a length error), 4097 is a length error
    refused("4096 bytes", &[vec![b'x'; 4096], b"\n".to_vec()].concat(), false, "must be a JSON object");
    refused("4097 bytes with a newline", &[vec![b'x'; 4097], b"\n".to_vec()].concat(), false, "longer than 4096");
    // an endless line with no newline at all: refused once the cap is passed, the worker does not buffer on
    refused("1 MiB without a newline", &vec![b'x'; 1 << 20], false, "longer than 4096");
}

#[test]
fn a_request_without_a_final_newline_at_end_of_input_is_still_parsed_strictly() {
    // EOF right after a valid stop: a clean end (exit 0, no message). A truncated one is refused.
    let (messages, code) = run(b"{\"op\":\"stop\"}", true);
    assert!(messages.is_empty(), "{messages:?}");
    assert_eq!(code, Some(0));
    refused("truncated at EOF", b"{\"op\":\"sto", true, "unterminated");
}
