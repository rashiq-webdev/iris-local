//! WASAPI shared-mode capture of the default render endpoint (loopback: what the PC plays) or the default capture endpoint
//! (the PC microphone), converted by the Windows audio engine to 48 kHz stereo float. Each `unsafe` block is one COM call;
//! the invariants are noted where they are not obvious. Everything is opened and released on the thread that calls `open`.

use crate::logic::{CHANNELS, RATE};
use windows::Win32::Foundation::{CloseHandle, HANDLE};
use windows::Win32::Media::Audio::*;
use windows::core::GUID;

/// KSDATAFORMAT_SUBTYPE_IEEE_FLOAT
const SUBTYPE_IEEE_FLOAT: GUID = GUID::from_u128(0x00000003_0000_0010_8000_00aa00389b71);
use windows::Win32::System::Com::*;
use windows::Win32::System::Performance::{QueryPerformanceCounter, QueryPerformanceFrequency};
use windows::Win32::System::Threading::{CreateEventW, WaitForSingleObject};

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Source {
    /// Everything the default output device plays.
    Loopback,
    /// The default capture device.
    Microphone,
}

pub struct Chunk<'a> {
    /// Interleaved stereo float, `frames * 2` samples. Silent packets are zero-filled.
    pub samples: &'a [f32],
    pub flags: u32,
    /// QPC time of the first sample, 100 ns units.
    pub stamp_100ns: u64,
}

pub struct Capture {
    client: IAudioClient,
    reader: IAudioCaptureClient,
    event: HANDLE,
    capacity: u32,
    frequency: i64,
    scratch: Vec<f32>,
    com: bool,
}

impl Capture {
    pub fn open(source: Source) -> Result<Capture, String> {
        let describe = |what: &'static str| move |e: windows::core::Error| format!("{what}: {e}");
        // SAFETY: COM is initialised once on this thread and released in Drop; every interface below is a refcounted wrapper.
        unsafe {
            let hr = CoInitializeEx(None, COINIT_MULTITHREADED);
            let com = hr.is_ok();
            let enumerator: IMMDeviceEnumerator =
                CoCreateInstance(&MMDeviceEnumerator, None, CLSCTX_ALL).map_err(describe("device enumerator"))?;
            let flow = if source == Source::Loopback { eRender } else { eCapture };
            let device = enumerator.GetDefaultAudioEndpoint(flow, eMultimedia).map_err(describe("default audio endpoint"))?;
            let client: IAudioClient = device.Activate(CLSCTX_ALL, None).map_err(describe("activate audio client"))?;
            let format = WAVEFORMATEXTENSIBLE {
                Format: WAVEFORMATEX {
                    wFormatTag: 0xFFFE, // WAVE_FORMAT_EXTENSIBLE
                    nChannels: CHANNELS as u16,
                    nSamplesPerSec: RATE,
                    nAvgBytesPerSec: RATE * 8,
                    nBlockAlign: 8,
                    wBitsPerSample: 32,
                    cbSize: 22,
                },
                Samples: WAVEFORMATEXTENSIBLE_0 { wValidBitsPerSample: 32 },
                dwChannelMask: 3,
                SubFormat: SUBTYPE_IEEE_FLOAT,
            };
            let mut flags = AUDCLNT_STREAMFLAGS_AUTOCONVERTPCM | AUDCLNT_STREAMFLAGS_SRC_DEFAULT_QUALITY | AUDCLNT_STREAMFLAGS_EVENTCALLBACK;
            if source == Source::Loopback {
                flags |= AUDCLNT_STREAMFLAGS_LOOPBACK;
            }
            // 30 ms buffer, like the Python worker; the Windows engine converts to stereo float for us.
            client
                .Initialize(AUDCLNT_SHAREMODE_SHARED, flags, 300_000, 0, &format as *const WAVEFORMATEXTENSIBLE as *const WAVEFORMATEX, None)
                .map_err(describe("initialise audio client"))?;
            let capacity = client.GetBufferSize().map_err(describe("buffer size"))?;
            if capacity == 0 || capacity > RATE / 5 {
                return Err("unsupported endpoint buffer size".into());
            }
            let event = CreateEventW(None, false, false, None).map_err(describe("event"))?;
            client.SetEventHandle(event).map_err(describe("event handle"))?;
            let reader: IAudioCaptureClient = client.GetService().map_err(describe("capture service"))?;
            let mut frequency = 0i64;
            QueryPerformanceFrequency(&mut frequency).map_err(describe("performance counter"))?;
            client.Start().map_err(describe("start"))?;
            Ok(Capture { client, reader, event, capacity, frequency, scratch: Vec::new(), com })
        }
    }

    /// Wait up to `timeout_ms` for the engine to signal data (it does every period, ~10 ms, while audio flows).
    pub fn wait(&self, timeout_ms: u32) {
        // SAFETY: `event` is owned by self and lives until Drop.
        let _ = unsafe { WaitForSingleObject(self.event, timeout_ms) };
    }

    pub fn now_100ns(&self) -> i64 {
        let mut now = 0i64;
        // SAFETY: plain out-parameter.
        let _ = unsafe { QueryPerformanceCounter(&mut now) };
        (now as i128 * 10_000_000 / self.frequency as i128) as i64
    }

    /// Hand the next captured packet (if any) to `f`. Errors are fatal for the session (the supervisor restarts it).
    pub fn read<R>(&mut self, f: impl FnOnce(Chunk) -> R) -> Result<Option<R>, String> {
        // SAFETY: GetBuffer returns a pointer valid until ReleaseBuffer; we copy out before releasing and never keep it.
        unsafe {
            let pending = self.reader.GetNextPacketSize().map_err(|e| format!("packet size: {e}"))?;
            if pending == 0 {
                return Ok(None);
            }
            let mut data: *mut u8 = std::ptr::null_mut();
            let mut frames = 0u32;
            let mut flags = 0u32;
            let mut stamp = 0u64;
            self.reader
                .GetBuffer(&mut data, &mut frames, &mut flags, None, Some(&mut stamp))
                .map_err(|e| format!("get buffer: {e}"))?;
            let outcome = (|| {
                if frames == 0 || frames > self.capacity {
                    return Err("invalid endpoint packet".to_string());
                }
                let count = frames as usize * CHANNELS;
                self.scratch.clear();
                if flags & 2 != 0 {
                    self.scratch.resize(count, 0.0); // AUDCLNT_BUFFERFLAGS_SILENT permits a null data pointer
                } else {
                    if data.is_null() {
                        return Err("missing endpoint samples".to_string());
                    }
                    let samples = std::slice::from_raw_parts(data as *const f32, count);
                    self.scratch.extend_from_slice(samples);
                }
                Ok(())
            })();
            let released = self.reader.ReleaseBuffer(frames).map_err(|e| format!("release buffer: {e}"));
            outcome?;
            released?;
            Ok(Some(f(Chunk { samples: &self.scratch, flags, stamp_100ns: stamp })))
        }
    }
}

impl Drop for Capture {
    fn drop(&mut self) {
        // SAFETY: stop the stream, then close the event we created; the interfaces release when the fields drop.
        unsafe {
            let _ = self.client.Stop();
            let _ = CloseHandle(self.event);
        }
        self.scratch.fill(0.0); // the last captured audio does not linger in this process's memory
        self.scratch.clear();
        if self.com {
            // CoUninitialize is deliberately not called here: the interfaces above still need COM while they drop, and the
            // worker process exits right after a session ends.
        }
    }
}
