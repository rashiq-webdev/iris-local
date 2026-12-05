//! Capture-only proof of concept: DXGI Desktop Duplication into a reusable staging texture.
//!
//!     jarvis-capture bench [--seconds 8] [--monitor 0] [--copy]
//!
//! Measures, per delivered desktop frame, the cost of getting the pixels into CPU memory the way a worker would
//! have to before handing them to an encoder that takes system-memory frames:
//!   acquire  : IDXGIOutputDuplication::AcquireNextFrame (waiting for the desktop to change is NOT counted: only
//!              the time from the call returning with a frame is, see `wait`)
//!   copy_gpu : CopyResource into one reusable CPU-readable staging texture
//!   map      : Map (the GPU->CPU transfer completes here)
//!   copy_cpu : optional (--copy) memcpy of the mapped rows into one reusable buffer, as an encoder hand-off would
//! It encodes nothing and sends nothing; frames are discarded. Secure desktops are not duplicated: when Windows
//! refuses (lock screen, UAC), that is reported and the program stops. It never tries to get around that.
//!
//! Unsafe boundary: every `unsafe` block below is a direct call into the Windows COM API, with the invariants noted
//! beside it. There is no other unsafe code.

use std::time::{Duration, Instant};

use jarvis_common::Stats;
use windows::core::Interface;
use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_UNKNOWN;
use windows::Win32::Graphics::Direct3D11::*;
use windows::Win32::Graphics::Dxgi::Common::DXGI_SAMPLE_DESC;
use windows::Win32::Graphics::Dxgi::*;

struct Options {
    seconds: f64,
    monitor: u32,
    copy: bool,
}

fn parse() -> Result<Options, String> {
    let mut args = std::env::args().skip(1);
    if args.next().as_deref() != Some("bench") {
        return Err("usage: jarvis-capture bench [--seconds N] [--monitor N] [--copy]".into());
    }
    let mut options = Options { seconds: 8.0, monitor: 0, copy: false };
    while let Some(flag) = args.next() {
        match flag.as_str() {
            "--seconds" => options.seconds = args.next().and_then(|v| v.parse().ok()).filter(|v: &f64| v.is_finite() && *v > 0.0 && *v <= 600.0).ok_or("--seconds needs a number from 0 to 600")?,
            "--monitor" => options.monitor = args.next().and_then(|v| v.parse().ok()).ok_or("--monitor needs a number")?,
            "--copy" => options.copy = true,
            other => return Err(format!("unknown option {other}")),
        }
    }
    Ok(options)
}

fn ms(since: Instant) -> f64 {
    since.elapsed().as_secs_f64() * 1000.0
}

fn run(options: &Options) -> Result<String, String> {
    unsafe {
        // SAFETY (whole block): COM objects are owned by the `windows` crate's smart pointers and released on drop;
        // every raw pointer handed to the API points at a local that outlives the call.
        let factory: IDXGIFactory1 = CreateDXGIFactory1().map_err(|e| format!("DXGI factory: {e}"))?;
        let mut found = None;
        let mut adapter_index = 0;
        while let Ok(adapter) = factory.EnumAdapters1(adapter_index) {
            // The first adapter with outputs, like FFmpeg's ddagrab (which numbers outputs of the first adapter).
            if let Ok(output) = adapter.EnumOutputs(options.monitor) {
                found = Some((adapter, output));
                break;
            }
            adapter_index += 1;
        }
        let (adapter, output) = found.ok_or("that monitor was not found on any adapter")?;
        let output_desc = output.GetDesc().map_err(|e| format!("output description: {e}"))?;
        let coords = output_desc.DesktopCoordinates;
        let (width, height) = ((coords.right - coords.left) as u32, (coords.bottom - coords.top) as u32);

        let mut device = None;
        let mut context = None;
        D3D11CreateDevice(
            &adapter,
            D3D_DRIVER_TYPE_UNKNOWN,
            windows::Win32::Foundation::HMODULE::default(),
            D3D11_CREATE_DEVICE_BGRA_SUPPORT,
            None,
            D3D11_SDK_VERSION,
            Some(&mut device),
            None,
            Some(&mut context),
        )
        .map_err(|e| format!("Direct3D device: {e}"))?;
        let device: ID3D11Device = device.ok_or("no Direct3D device")?;
        let context: ID3D11DeviceContext = context.ok_or("no Direct3D context")?;

        let duplication = output
            .cast::<IDXGIOutput1>()
            .map_err(|e| format!("IDXGIOutput1: {e}"))?
            .DuplicateOutput(&device)
            .map_err(|e| format!("DuplicateOutput refused: {e} (a secure desktop, another session, or the output is already duplicated)"))?;

        // One staging texture, created once and reused for every frame (no per-frame allocation).
        let desc = D3D11_TEXTURE2D_DESC {
            Width: width,
            Height: height,
            MipLevels: 1,
            ArraySize: 1,
            Format: windows::Win32::Graphics::Dxgi::Common::DXGI_FORMAT_B8G8R8A8_UNORM,
            SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
            Usage: D3D11_USAGE_STAGING,
            BindFlags: 0,
            CPUAccessFlags: D3D11_CPU_ACCESS_READ.0 as u32,
            MiscFlags: 0,
        };
        let mut staging = None;
        device.CreateTexture2D(&desc, None, Some(&mut staging)).map_err(|e| format!("staging texture: {e}"))?;
        let staging: ID3D11Texture2D = staging.ok_or("no staging texture")?;

        let mut sink: Vec<u8> = if options.copy { vec![0u8; (width * height * 4) as usize] } else { Vec::new() };
        let (mut acquire, mut copy_gpu, mut map, mut copy_cpu, mut total, mut wait) =
            (Stats::default(), Stats::default(), Stats::default(), Stats::default(), Stats::default(), Stats::default());
        let (mut frames, mut timeouts) = (0u64, 0u64);
        let mut dirty_rects = Stats::default();
        let began = Instant::now();
        let end = began + Duration::from_secs_f64(options.seconds);
        let mut last_ok = Instant::now();
        while Instant::now() < end {
            let waiting = Instant::now();
            let mut info = DXGI_OUTDUPL_FRAME_INFO::default();
            let mut resource = None;
            match duplication.AcquireNextFrame(50, &mut info, &mut resource) {
                Ok(()) => {}
                Err(e) if e.code() == DXGI_ERROR_WAIT_TIMEOUT => {
                    timeouts += 1;
                    continue;
                }
                Err(e) => return Err(format!("AcquireNextFrame: {e} (the screen mode changed, or a secure desktop took over)")),
            }
            let got = Instant::now();
            wait.push((got - waiting).as_secs_f64() * 1000.0);
            if info.LastPresentTime == 0 {
                // Only the mouse moved: no new picture. Release and do not count it as a frame.
                let _ = duplication.ReleaseFrame();
                continue;
            }
            let texture: ID3D11Texture2D = resource.ok_or("no frame resource")?.cast().map_err(|e| format!("frame texture: {e}"))?;
            acquire.push(ms(got));
            let t = Instant::now();
            context.CopyResource(&staging, &texture);
            copy_gpu.push(ms(t));
            let t = Instant::now();
            let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
            context.Map(&staging, 0, D3D11_MAP_READ, 0, Some(&mut mapped)).map_err(|e| format!("Map: {e}"))?;
            map.push(ms(t));
            if options.copy {
                let t = Instant::now();
                // SAFETY: the mapped region is `RowPitch * height` bytes; each row's first `width * 4` bytes are
                // copied into `sink`, which holds exactly `width * height * 4` bytes.
                let pitch = mapped.RowPitch as usize;
                let row = (width * 4) as usize;
                for y in 0..height as usize {
                    let src = std::slice::from_raw_parts((mapped.pData as *const u8).add(y * pitch), row);
                    sink[y * row..(y + 1) * row].copy_from_slice(src);
                }
                copy_cpu.push(ms(t));
            }
            context.Unmap(&staging, 0);
            drop(texture);
            let _ = duplication.ReleaseFrame();
            total.push(ms(got));
            dirty_rects.push(info.TotalMetadataBufferSize as f64);
            frames += 1;
            last_ok = Instant::now();
        }
        let seconds = began.elapsed().as_secs_f64();
        let _ = last_ok;
        Ok(format!(
            r#"{{"worker":"rust-dxgi-capture-only","width":{width},"height":{height},"monitor":{monitor},"copy_to_buffer":{copy},"seconds":{seconds:.2},"frames":{frames},"fps":{fps:.2},"timeouts":{timeouts},"ms":{{"wait_for_new_frame":{wait},"acquire_to_ready":{acquire},"copy_gpu":{copy_gpu},"map":{map},"copy_cpu":{copy_cpu},"capture_total":{total}}}}}"#,
            monitor = options.monitor,
            copy = options.copy,
            fps = frames as f64 / seconds,
            wait = wait.json(),
            acquire = acquire.json(),
            copy_gpu = copy_gpu.json(),
            map = map.json(),
            copy_cpu = copy_cpu.json(),
            total = total.json(),
        ))
    }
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
