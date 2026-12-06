//! Read-only GPU facts for the NVENC evaluation (not part of the product, never wired into the worker).
//!
//!   jarvis-gpu-probe adapters
//!       every DXGI adapter with vendor, memory, and the outputs (monitors) it owns. The adapter that owns the display
//!       output is the only one Desktop Duplication can capture from.
//!   jarvis-gpu-probe copycost [--seconds N] [--width W --height H]
//!       what moving one frame between adapters costs: GPU -> CPU read-back on the adapter that owns the display, and
//!       CPU -> GPU upload on another adapter. Uses empty textures (the copy cost does not depend on the content).
//!
//! It creates no duplication, opens no encoder and changes no setting. Time-sensitive runs must hold the machine's
//! benchmark lock (see docs/performance/NVENC_EVALUATION.md).

use std::time::{Duration, Instant};

use jarvis_common::Stats;
use windows::Win32::Foundation::HMODULE;
use windows::Win32::Graphics::Direct3D::D3D_DRIVER_TYPE_UNKNOWN;
use windows::Win32::Graphics::Direct3D11::*;
use windows::Win32::Graphics::Dxgi::Common::*;
use windows::Win32::Graphics::Dxgi::*;

const VENDORS: [(u32, &str); 3] = [(0x10DE, "NVIDIA"), (0x8086, "Intel"), (0x1002, "AMD")];

fn utf16_name(buf: &[u16]) -> String {
    let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
    String::from_utf16_lossy(&buf[..end])
}

fn vendor(id: u32) -> String {
    VENDORS.iter().find(|(v, _)| *v == id).map(|(_, n)| n.to_string()).unwrap_or_else(|| format!("0x{id:04X}"))
}

struct AdapterInfo {
    adapter: IDXGIAdapter1,
    name: String,
    vendor_id: u32,
    luid: (i32, u32),
    dedicated_mb: u64,
    software: bool,
    outputs: Vec<(String, (i32, i32, i32, i32), bool)>,
}

fn adapters() -> Result<Vec<AdapterInfo>, String> {
    // SAFETY: plain DXGI enumeration; out-pointers are locals and the `windows` smart pointers release each object.
    unsafe {
        let factory: IDXGIFactory1 = CreateDXGIFactory1().map_err(|e| format!("DXGI factory: {e}"))?;
        let mut list = Vec::new();
        let mut index = 0;
        while let Ok(adapter) = factory.EnumAdapters1(index) {
            let desc = adapter.GetDesc1().map_err(|e| format!("adapter description: {e}"))?;
            let mut outputs = Vec::new();
            let mut o = 0;
            while let Ok(output) = adapter.EnumOutputs(o) {
                if let Ok(d) = output.GetDesc() {
                    outputs.push((
                        utf16_name(&d.DeviceName),
                        (d.DesktopCoordinates.left, d.DesktopCoordinates.top, d.DesktopCoordinates.right, d.DesktopCoordinates.bottom),
                        d.AttachedToDesktop.as_bool(),
                    ));
                }
                o += 1;
            }
            list.push(AdapterInfo {
                name: utf16_name(&desc.Description),
                vendor_id: desc.VendorId,
                luid: (desc.AdapterLuid.HighPart, desc.AdapterLuid.LowPart),
                dedicated_mb: desc.DedicatedVideoMemory as u64 / (1024 * 1024),
                software: desc.Flags & DXGI_ADAPTER_FLAG_SOFTWARE.0 as u32 != 0,
                outputs,
                adapter,
            });
            index += 1;
        }
        Ok(list)
    }
}

fn json_string(text: &str) -> String {
    let mut out = String::from("\"");
    for c in text.chars() {
        match c {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            c if (c as u32) < 0x20 => out.push_str(&format!("\\u{:04x}", c as u32)),
            c => out.push(c),
        }
    }
    out.push('"');
    out
}

fn print_adapters() -> Result<(), String> {
    let list = adapters()?;
    let items: Vec<String> = list
        .iter()
        .map(|a| {
            let outputs: Vec<String> = a
                .outputs
                .iter()
                .map(|(n, r, attached)| format!(r#"{{"device":{},"rect":[{},{},{},{}],"attached":{}}}"#, json_string(n), r.0, r.1, r.2, r.3, attached))
                .collect();
            format!(
                r#"{{"name":{},"vendor":{},"luid":"{:08x}:{:08x}","dedicated_mb":{},"software":{},"outputs":[{}]}}"#,
                json_string(&a.name),
                json_string(&vendor(a.vendor_id)),
                a.luid.0 as u32,
                a.luid.1,
                a.dedicated_mb,
                a.software,
                outputs.join(",")
            )
        })
        .collect();
    println!(r#"{{"adapters":[{}]}}"#, items.join(","));
    Ok(())
}

struct Dev {
    device: ID3D11Device,
    context: ID3D11DeviceContext,
    query: ID3D11Query,
}

fn device_on(adapter: &IDXGIAdapter1) -> Result<Dev, String> {
    let mut device = None;
    let mut context = None;
    // SAFETY: out-pointers are locals; the adapter is a live COM pointer.
    unsafe {
        D3D11CreateDevice(adapter, D3D_DRIVER_TYPE_UNKNOWN, HMODULE::default(), D3D11_CREATE_DEVICE_BGRA_SUPPORT, None, D3D11_SDK_VERSION, Some(&mut device), None, Some(&mut context))
    }
    .map_err(|e| format!("Direct3D device: {e}"))?;
    let device: ID3D11Device = device.ok_or("no device")?;
    let context: ID3D11DeviceContext = context.ok_or("no context")?;
    let mut query = None;
    // SAFETY: descriptor and out-pointer are locals.
    unsafe { device.CreateQuery(&D3D11_QUERY_DESC { Query: D3D11_QUERY_EVENT, MiscFlags: 0 }, Some(&mut query)) }.map_err(|e| format!("query: {e}"))?;
    Ok(Dev { device, context, query: query.ok_or("no query")? })
}

fn texture(dev: &Dev, format: DXGI_FORMAT, w: u32, h: u32, usage: D3D11_USAGE, cpu: u32) -> Result<ID3D11Texture2D, String> {
    let desc = D3D11_TEXTURE2D_DESC {
        Width: w,
        Height: h,
        MipLevels: 1,
        ArraySize: 1,
        Format: format,
        SampleDesc: DXGI_SAMPLE_DESC { Count: 1, Quality: 0 },
        Usage: usage,
        BindFlags: 0,
        CPUAccessFlags: cpu,
        MiscFlags: 0,
    };
    let mut t = None;
    // SAFETY: descriptor and out-pointer are locals.
    unsafe { dev.device.CreateTexture2D(&desc, None, Some(&mut t)) }.map_err(|e| format!("texture {format:?} {w}x{h}: {e}"))?;
    t.ok_or_else(|| "no texture".to_string())
}

/// Block until the GPU has finished everything queued so far.
fn wait_gpu(dev: &Dev) {
    // SAFETY: End/GetData on a query we own; GetData writes one 4-byte BOOL into the local.
    unsafe {
        dev.context.End(&dev.query);
        dev.context.Flush();
        let mut done: i32 = 0;
        let pointer = &mut done as *mut i32 as *mut core::ffi::c_void;
        while dev.context.GetData(&dev.query, Some(pointer), 4, 0).is_ok() && done == 0 {
            std::hint::spin_loop();
        }
    }
}

/// Bytes of one frame in `format` (NV12 = 12 bits per pixel, BGRA = 32).
fn frame_bytes(format: DXGI_FORMAT, w: u32, h: u32) -> usize {
    if format == DXGI_FORMAT_NV12 {
        (w * h * 3 / 2) as usize
    } else {
        (w * h * 4) as usize
    }
}

/// Whether `rows` rows of `row_bytes` fit a buffer of `buffer_len` bytes (the caller's side) and a mapped surface whose
/// rows are `pitch` bytes apart and `rows` rows tall (the GPU side: a row of pixels must not be wider than the pitch).
/// All arithmetic is checked, so no size can wrap around and pass.
fn copy_fits(rows: u32, row_bytes: usize, buffer_len: usize, pitch: usize) -> Result<(), String> {
    let rows = rows as usize;
    let total = rows.checked_mul(row_bytes).ok_or("rows * row_bytes overflows")?;
    if total > buffer_len {
        return Err(format!("{rows} rows of {row_bytes} bytes do not fit a {buffer_len} byte buffer"));
    }
    if row_bytes > pitch {
        return Err(format!("a row of {row_bytes} bytes is wider than the surface pitch {pitch}"));
    }
    pitch.checked_mul(rows).ok_or("pitch * rows overflows")?;
    Ok(())
}

/// GPU -> CPU: copy the default texture into a staging texture, map it, and copy the pixels out (what handing a frame to
/// an encoder on another adapter has to do first).
fn read_back(dev: &Dev, src: &ID3D11Texture2D, staging: &ID3D11Texture2D, rows: u32, row_bytes: usize, out: &mut [u8]) -> Result<f64, String> {
    let started = Instant::now();
    // SAFETY: both textures belong to `dev` and have identical size/format; Map's pointer is read only while mapped and
    // each row copy stays inside the mapped pitch*rows range.
    unsafe {
        dev.context.CopyResource(staging, src);
        let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
        dev.context.Map(staging, 0, D3D11_MAP_READ, 0, Some(&mut mapped)).map_err(|e| format!("Map read: {e}"))?;
        let pitch = mapped.RowPitch as usize;
        if let Err(e) = copy_fits(rows, row_bytes, out.len(), pitch) {
            dev.context.Unmap(staging, 0);
            return Err(e);
        }
        let base = mapped.pData as *const u8;
        for row in 0..rows as usize {
            std::ptr::copy_nonoverlapping(base.add(row * pitch), out.as_mut_ptr().add(row * row_bytes), row_bytes);
        }
        dev.context.Unmap(staging, 0);
    }
    Ok(started.elapsed().as_secs_f64() * 1000.0)
}

/// CPU -> GPU: write the pixels into a staging texture and copy it to the default texture, waiting for the GPU.
fn upload(dev: &Dev, dst: &ID3D11Texture2D, staging: &ID3D11Texture2D, rows: u32, row_bytes: usize, data: &[u8]) -> Result<f64, String> {
    let started = Instant::now();
    // SAFETY: as in `read_back`, writing instead of reading.
    unsafe {
        let mut mapped = D3D11_MAPPED_SUBRESOURCE::default();
        dev.context.Map(staging, 0, D3D11_MAP_WRITE, 0, Some(&mut mapped)).map_err(|e| format!("Map write: {e}"))?;
        let pitch = mapped.RowPitch as usize;
        if let Err(e) = copy_fits(rows, row_bytes, data.len(), pitch) {
            dev.context.Unmap(staging, 0);
            return Err(e);
        }
        let base = mapped.pData as *mut u8;
        for row in 0..rows as usize {
            std::ptr::copy_nonoverlapping(data.as_ptr().add(row * row_bytes), base.add(row * pitch), row_bytes);
        }
        dev.context.Unmap(staging, 0);
        dev.context.CopyResource(dst, staging);
    }
    wait_gpu(dev);
    Ok(started.elapsed().as_secs_f64() * 1000.0)
}

struct Options {
    seconds: f64,
    width: u32,
    height: u32,
}

fn copycost(o: &Options) -> Result<(), String> {
    let list = adapters()?;
    let display = list.iter().find(|a| !a.outputs.is_empty() && !a.software).ok_or("no hardware adapter owns an output")?;
    let other = list.iter().find(|a| a.vendor_id == 0x10DE && !a.software);
    let mut results = Vec::new();
    for (label, format) in [("NV12", DXGI_FORMAT_NV12), ("BGRA", DXGI_FORMAT_B8G8R8A8_UNORM)] {
        let (w, h) = (o.width, o.height);
        let row_bytes = if format == DXGI_FORMAT_NV12 { w as usize } else { w as usize * 4 };
        let rows = if format == DXGI_FORMAT_NV12 { h * 3 / 2 } else { h };
        let mut frame = vec![0u8; frame_bytes(format, w, h)];
        let source = device_on(&display.adapter)?;
        let src = texture(&source, format, w, h, D3D11_USAGE_DEFAULT, 0)?;
        let stage_read = texture(&source, format, w, h, D3D11_USAGE_STAGING, D3D11_CPU_ACCESS_READ.0 as u32)?;
        let (mut read, mut write, mut both) = (Stats::default(), Stats::default(), Stats::default());
        let target = match other {
            Some(a) if a.luid != display.luid => Some(device_on(&a.adapter)?),
            _ => None,
        };
        let target_tex = match &target {
            Some(t) => Some((texture(t, format, w, h, D3D11_USAGE_DEFAULT, 0)?, texture(t, format, w, h, D3D11_USAGE_STAGING, D3D11_CPU_ACCESS_WRITE.0 as u32)?)),
            None => None,
        };
        wait_gpu(&source);
        let deadline = Instant::now() + Duration::from_secs_f64(o.seconds);
        let mut count = 0u32;
        while Instant::now() < deadline || count < 20 {
            let started = Instant::now();
            let r = read_back(&source, &src, &stage_read, rows, row_bytes, &mut frame)?;
            read.push(r);
            if let (Some(t), Some((dst, stage))) = (&target, &target_tex) {
                let u = upload(t, dst, stage, rows, row_bytes, &frame)?;
                write.push(u);
                both.push(started.elapsed().as_secs_f64() * 1000.0);
            }
            count += 1;
            std::thread::sleep(Duration::from_millis(4)); // about the cadence of a 60 fps stream, never a busy loop
        }
        results.push(format!(
            r#"{{"format":"{label}","size":"{w}x{h}","bytes_per_frame":{},"frames":{count},"read_back_ms":{},"upload_ms":{},"read_back_plus_upload_ms":{}}}"#,
            frame.len(),
            read.json(),
            write.json(),
            both.json()
        ));
    }
    println!(
        r#"{{"display_adapter":{},"upload_adapter":{},"results":[{}]}}"#,
        json_string(&display.name),
        json_string(&other.map(|a| a.name.clone()).unwrap_or_else(|| "none".into())),
        results.join(",")
    );
    Ok(())
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut o = Options { seconds: 5.0, width: 1920, height: 1080 };
    let mut it = args.iter().skip(1);
    let mut bad = None;
    while let Some(flag) = it.next() {
        let value = it.next();
        match (flag.as_str(), value) {
            ("--seconds", Some(v)) => o.seconds = v.parse().ok().filter(|s: &f64| (0.5..=120.0).contains(s)).unwrap_or_else(|| { bad = Some("--seconds needs 0.5 to 120"); 5.0 }),
            ("--width", Some(v)) => o.width = v.parse().ok().filter(|w: &u32| *w >= 16 && *w <= 7680 && w % 2 == 0).unwrap_or_else(|| { bad = Some("--width needs an even number from 16 to 7680"); 1920 }),
            ("--height", Some(v)) => o.height = v.parse().ok().filter(|h: &u32| *h >= 16 && *h <= 4320 && h % 2 == 0).unwrap_or_else(|| { bad = Some("--height needs an even number from 16 to 4320"); 1080 }),
            _ => bad = Some("unknown option"),
        }
    }
    let result = match (args.first().map(String::as_str), bad) {
        (_, Some(message)) => Err(message.to_string()),
        (Some("adapters"), None) => print_adapters(),
        (Some("copycost"), None) => copycost(&o),
        _ => Err("usage: jarvis-gpu-probe adapters | copycost [--seconds N] [--width W --height H]".to_string()),
    };
    if let Err(message) = result {
        eprintln!("{message}");
        std::process::exit(2);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn copies_are_checked_before_any_pointer_arithmetic() {
        assert!(copy_fits(1080, 1920, 1080 * 1920, 2048).is_ok());
        assert!(copy_fits(1080, 1920, 1080 * 1920 - 1, 2048).is_err(), "buffer one byte short");
        assert!(copy_fits(10, 2049, 100_000, 2048).is_err(), "row wider than the pitch");
        assert!(copy_fits(u32::MAX, usize::MAX, usize::MAX, usize::MAX).is_err(), "multiplication overflow");
        assert!(copy_fits(0, 10, 0, 10).is_ok());
    }

    #[test]
    fn json_strings_are_escaped() {
        // input: a"b\c  (one quote, one backslash) -> output: "a\"b\\c"
        assert_eq!(json_string(r#"a"b\c"#), r#""a\"b\\c""#);
        assert_eq!(json_string("x\ny"), r#""x\u000ay""#);
    }

    #[test]
    fn frame_sizes_match_the_pixel_formats() {
        assert_eq!(frame_bytes(DXGI_FORMAT_NV12, 1920, 1080), 3_110_400);
        assert_eq!(frame_bytes(DXGI_FORMAT_B8G8R8A8_UNORM, 1280, 720), 3_686_400);
    }

    #[test]
    fn vendors_are_named_and_unknown_ids_are_hex() {
        assert_eq!(vendor(0x10DE), "NVIDIA");
        assert_eq!(vendor(0x8086), "Intel");
        assert_eq!(vendor(0x1414), "0x1414");
        assert_eq!(utf16_name(&[72, 105, 0, 99]), "Hi");
    }
}
