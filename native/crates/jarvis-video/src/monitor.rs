//! Which monitor is being captured, and proof of it. This is the security-relevant half of the worker: the Python
//! parent decides which screen a viewer may see, so the worker must duplicate exactly the output it was asked for and
//! report the internal CCD monitor path of that output (the same string `extended_display.capture_path` produces).
//!
//! * The monitor index is the Python one: `EnumDisplayMonitors` order (physical pixels: the process is per-monitor
//!   DPI aware), sorted primary first, then by x, then by y (`video_stream.monitors`).
//! * The index is resolved to the monitor's GDI device name, then to the one attached DXGI output with that name across
//!   all adapters; zero or several matches are refused.
//! * The CCD path is found as `capture_path` does: `QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS)`, exactly one path whose
//!   source GDI name equals the device name, whose source mode position and size equal the monitor's rectangle; the
//!   answer is that path's target `monitorDevicePath`, lower-cased.
//! * `generation()` is `DdQueryDisplaySettingsUniqueness` (gdi32 `GdiEntry13`), which changes on any display mode or
//!   desktop switch; the worker reads it before identification, after it and on every request.
//!
//! Each `unsafe` block is one Windows API call or a tiny group, with its invariant in a comment.

use windows::core::{s, w};
use windows::Win32::Devices::Display::*;
use windows::Win32::Foundation::{ERROR_INSUFFICIENT_BUFFER, ERROR_SUCCESS, LPARAM, RECT};
use windows::Win32::Graphics::Dxgi::*;
use windows::Win32::Graphics::Gdi::{EnumDisplayMonitors, GetMonitorInfoW, HDC, HMONITOR, MONITORINFOEXW};
use windows::Win32::System::LibraryLoader::{GetModuleHandleW, GetProcAddress};
use windows::Win32::UI::HiDpi::{GetDpiForMonitor, SetProcessDpiAwarenessContext, DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2, MDT_EFFECTIVE_DPI};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MonitorInfo {
    pub index: usize,
    pub x: i32,
    pub y: i32,
    pub w: i32,
    pub h: i32,
    pub primary: bool,
    /// The GDI device name, e.g. `\\.\DISPLAY1`.
    pub device: String,
    /// Effective DPI of this monitor (96 = 100 % scaling); 96 when Windows does not say.
    pub dpi: u32,
}

/// Make this process per-monitor DPI aware (physical pixels), before any monitor query. Failing is tolerated only when
/// the process is already aware (the call then reports access denied).
pub fn set_dpi_aware() {
    // SAFETY: a process-wide flag call with a constant argument.
    unsafe {
        let _ = SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
    }
}

fn monitor_dpi(handle: HMONITOR) -> u32 {
    let (mut x, mut y) = (0u32, 0u32);
    // SAFETY: out-pointers are locals; the handle came from EnumDisplayMonitors a moment ago.
    match unsafe { GetDpiForMonitor(handle, MDT_EFFECTIVE_DPI, &mut x, &mut y) } {
        Ok(()) if x > 0 => x,
        _ => 96,
    }
}

/// Identity pin: the first target proven for a worker must be the target proven by every later open.
pub fn check_pin(pinned: Option<&str>, now: &str) -> Result<(), String> {
    match pinned {
        Some(first) if first != now => Err("the selected monitor is now a different display than the one authorised; the session was ended".into()),
        _ => Ok(()),
    }
}

/// What changed between two topology snapshots, as a short stable reason for logs and the parent.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Snapshot {
    pub monitors: Vec<(String, i32, i32, i32, i32, bool, u32)>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum Change {
    None,
    /// Same displays, different resolution, position, scale or primary: reopen is safe (the identity pin still applies).
    Reconfigured,
    /// A display appeared or disappeared.
    Count { before: usize, after: usize },
    /// The device behind the monitor index is a different one.
    Replaced,
}

pub fn classify(before: &Snapshot, after: &Snapshot, index: usize) -> Change {
    if before == after {
        return Change::None;
    }
    if before.monitors.len() != after.monitors.len() {
        return Change::Count { before: before.monitors.len(), after: after.monitors.len() };
    }
    match (before.monitors.get(index), after.monitors.get(index)) {
        (Some(a), Some(b)) if a.0.to_lowercase() == b.0.to_lowercase() => Change::Reconfigured,
        _ => Change::Replaced,
    }
}

pub fn snapshot() -> Result<Snapshot, String> {
    Ok(Snapshot { monitors: list_monitors()?.into_iter().map(|m| (m.device, m.x, m.y, m.w, m.h, m.primary, m.dpi)).collect() })
}

fn utf16_name(buf: &[u16]) -> String {
    let end = buf.iter().position(|&c| c == 0).unwrap_or(buf.len());
    String::from_utf16_lossy(&buf[..end])
}

/// Python's `monitors()` order: primary first, then by x, then by y (stable), then numbered.
pub fn order_monitors(mut found: Vec<MonitorInfo>) -> Vec<MonitorInfo> {
    found.sort_by_key(|m| (!m.primary, m.x, m.y));
    for (index, m) in found.iter_mut().enumerate() {
        m.index = index;
    }
    found
}

unsafe extern "system" fn collect(handle: HMONITOR, _dc: HDC, _rect: *mut RECT, data: LPARAM) -> windows::core::BOOL {
    // SAFETY (callback): `data` is the address of the Vec that `list_monitors` passed and keeps alive for the whole
    // EnumDisplayMonitors call; Windows calls this on the same thread, one monitor at a time.
    let found = unsafe { &mut *(data.0 as *mut Vec<MonitorInfo>) };
    let mut info = MONITORINFOEXW::default();
    info.monitorInfo.cbSize = std::mem::size_of::<MONITORINFOEXW>() as u32;
    // SAFETY: `info.cbSize` holds the struct's size as the API requires; the pointer is to a local.
    if unsafe { GetMonitorInfoW(handle, &mut info as *mut MONITORINFOEXW as *mut _) }.as_bool() {
        let r = info.monitorInfo.rcMonitor;
        found.push(MonitorInfo { index: 0, x: r.left, y: r.top, w: r.right - r.left, h: r.bottom - r.top, primary: info.monitorInfo.dwFlags & 1 != 0, device: utf16_name(&info.szDevice), dpi: monitor_dpi(handle) });
    }
    true.into()
}

pub fn list_monitors() -> Result<Vec<MonitorInfo>, String> {
    let mut found: Vec<MonitorInfo> = Vec::new();
    // SAFETY: the callback only dereferences the pointer to `found`, which outlives this synchronous call.
    let ok = unsafe { EnumDisplayMonitors(None, None, Some(collect), LPARAM(&mut found as *mut Vec<MonitorInfo> as isize)) };
    if !ok.as_bool() {
        return Err("EnumDisplayMonitors failed".into());
    }
    if found.is_empty() {
        return Err("No monitor found.".into());
    }
    Ok(order_monitors(found))
}

/// The one element, or an error naming how many matched.
pub fn only<T>(mut matches: Vec<T>, what: &str) -> Result<T, String> {
    if matches.len() == 1 {
        Ok(matches.remove(0))
    } else {
        Err(format!("{} matches for {what}; exactly one is required", matches.len()))
    }
}

/// The attached DXGI output whose device name is `device` (case-insensitive), searched on every adapter; exactly one.
pub fn find_output(device: &str) -> Result<(IDXGIAdapter1, IDXGIOutput, RECT), String> {
    // SAFETY: plain DXGI enumeration; out-pointers are locals and the `windows` smart pointers release each object.
    unsafe {
        let factory: IDXGIFactory1 = CreateDXGIFactory1().map_err(|e| format!("DXGI factory: {e}"))?;
        let mut matches = Vec::new();
        let mut a = 0;
        while let Ok(adapter) = factory.EnumAdapters1(a) {
            let mut o = 0;
            while let Ok(output) = adapter.EnumOutputs(o) {
                let desc = output.GetDesc().map_err(|e| format!("output description: {e}"))?;
                if desc.AttachedToDesktop.as_bool() && utf16_name(&desc.DeviceName).to_lowercase() == device.to_lowercase() {
                    matches.push((adapter.clone(), output, desc.DesktopCoordinates));
                }
                o += 1;
            }
            a += 1;
        }
        only(matches, &format!("the DXGI output {device}"))
    }
}

/// `DdQueryDisplaySettingsUniqueness`: changes whenever the display configuration or the active desktop changes.
/// None when this Windows does not export it (then identity cannot be established).
pub fn generation() -> Option<u32> {
    // SAFETY: gdi32 is always loaded in a process that uses GDI/DXGI; GetProcAddress gives a pointer to an exported
    // function that takes no arguments and returns an integer (what the Python worker also calls through ctypes).
    unsafe {
        let module = GetModuleHandleW(w!("gdi32.dll")).ok()?;
        let function = GetProcAddress(module, s!("GdiEntry13"))?;
        let call: unsafe extern "system" fn() -> u32 = std::mem::transmute(function);
        Some(call())
    }
}

/// A path's source GDI device name.
fn source_name(path: &DISPLAYCONFIG_PATH_INFO) -> Result<String, String> {
    let mut info = DISPLAYCONFIG_SOURCE_DEVICE_NAME::default();
    info.header.r#type = DISPLAYCONFIG_DEVICE_INFO_GET_SOURCE_NAME;
    info.header.size = std::mem::size_of::<DISPLAYCONFIG_SOURCE_DEVICE_NAME>() as u32;
    info.header.adapterId = path.sourceInfo.adapterId;
    info.header.id = path.sourceInfo.id;
    // SAFETY: the request packet is a local struct whose header carries its own size and type.
    let error = unsafe { DisplayConfigGetDeviceInfo(&mut info.header) };
    let name = utf16_name(&info.viewGdiDeviceName);
    if error != 0 || name.is_empty() {
        return Err("Windows could not identify a display source.".into());
    }
    Ok(name)
}

/// A path's target `monitorDevicePath`.
fn target_path(path: &DISPLAYCONFIG_PATH_INFO) -> Result<String, String> {
    let mut info = DISPLAYCONFIG_TARGET_DEVICE_NAME::default();
    info.header.r#type = DISPLAYCONFIG_DEVICE_INFO_GET_TARGET_NAME;
    info.header.size = std::mem::size_of::<DISPLAYCONFIG_TARGET_DEVICE_NAME>() as u32;
    info.header.adapterId = path.targetInfo.adapterId;
    info.header.id = path.targetInfo.id;
    // SAFETY: as in `source_name`.
    let error = unsafe { DisplayConfigGetDeviceInfo(&mut info.header) };
    let name = utf16_name(&info.monitorDevicePath);
    if error != 0 || name.is_empty() {
        return Err("Windows could not identify a display.".into());
    }
    Ok(name)
}

fn query_active() -> Result<(Vec<DISPLAYCONFIG_PATH_INFO>, Vec<DISPLAYCONFIG_MODE_INFO>), String> {
    for _ in 0..5 {
        // the layout can change between the two calls
        let (mut paths_n, mut modes_n) = (0u32, 0u32);
        // SAFETY: out-pointers are locals.
        let error = unsafe { GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS, &mut paths_n, &mut modes_n) };
        if error != ERROR_SUCCESS {
            return Err(format!("GetDisplayConfigBufferSizes failed ({})", error.0));
        }
        let mut paths = vec![DISPLAYCONFIG_PATH_INFO::default(); paths_n as usize];
        let mut modes = vec![DISPLAYCONFIG_MODE_INFO::default(); modes_n as usize];
        // SAFETY: the vectors have exactly the element counts passed in; the API writes at most that many and reports the
        // number it filled.
        let error = unsafe { QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS, &mut paths_n, paths.as_mut_ptr(), &mut modes_n, modes.as_mut_ptr(), None) };
        if error == ERROR_INSUFFICIENT_BUFFER {
            continue;
        }
        if error != ERROR_SUCCESS {
            return Err(format!("QueryDisplayConfig failed ({})", error.0));
        }
        paths.truncate(paths_n as usize);
        modes.truncate(modes_n as usize);
        return Ok((paths, modes));
    }
    Err("The display layout kept changing.".into())
}

/// `extended_display.capture_path(device, monitor)`: the CCD target path of the active path whose source is `device` and
/// whose desktop rectangle is the monitor's, lower-cased. None when there is not exactly one such path (a clone, or a
/// disconnected source), when the rectangle differs, or when Windows cannot name it: the caller then cannot identify.
pub fn capture_path(device: &str, monitor: &MonitorInfo) -> Option<String> {
    let (paths, modes) = query_active().ok()?;
    let mut matches = Vec::new();
    for path in &paths {
        if source_name(path).ok()?.to_lowercase() == device.to_lowercase() {
            matches.push(path);
        }
    }
    let path = only(matches, "the display source").ok()?;
    // SAFETY: without QDC_VIRTUAL_MODE_AWARE the union holds the plain mode index (what the Python code reads too).
    let index = unsafe { path.sourceInfo.Anonymous.modeInfoIdx } as usize;
    let mode = modes.get(index)?;
    if mode.infoType != DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE {
        return None;
    }
    // SAFETY: infoType says this union member is the source mode.
    let source = unsafe { mode.Anonymous.sourceMode };
    if (source.position.x, source.position.y, source.width as i64, source.height as i64) != (monitor.x, monitor.y, monitor.w as i64, monitor.h as i64) {
        return None;
    }
    target_path(path).ok().map(|p| p.to_lowercase())
}

/// A JSON description of what this module sees (for `jarvis-video display-info`, compared with the Python code in a
/// test): the ordered monitors, the display generation and every active CCD path with its source name and rectangle.
pub fn describe() -> Result<String, String> {
    let q = |s: &str| crate::logic::json_string(s);
    let monitors: Vec<String> = list_monitors()?
        .iter()
        .map(|m| format!("{{\"index\":{},\"x\":{},\"y\":{},\"w\":{},\"h\":{},\"primary\":{},\"device\":{},\"dpi\":{}}}", m.index, m.x, m.y, m.w, m.h, m.primary, q(&m.device), m.dpi))
        .collect();
    let (paths, modes) = query_active()?;
    let mut rows = Vec::new();
    for path in &paths {
        // SAFETY: as in `capture_path`: the plain mode index, and the union member named by infoType.
        let index = unsafe { path.sourceInfo.Anonymous.modeInfoIdx } as usize;
        let rect = modes.get(index).filter(|m| m.infoType == DISPLAYCONFIG_MODE_INFO_TYPE_SOURCE).map(|m| {
            // SAFETY: infoType says this union member is the source mode.
            let s = unsafe { m.Anonymous.sourceMode };
            format!("[{},{},{},{}]", s.position.x, s.position.y, s.width, s.height)
        });
        rows.push(format!(
            "{{\"source\":{},\"rect\":{},\"target\":{},\"rotation\":{}}}",
            q(&source_name(path).unwrap_or_default()),
            rect.unwrap_or_else(|| "null".into()),
            q(&target_path(path).unwrap_or_default().to_lowercase()),
            path.targetInfo.rotation.0
        ));
    }
    let generation = generation().map(|g| g.to_string()).unwrap_or_else(|| "null".into());
    Ok(format!("{{\"monitors\":[{}],\"generation\":{},\"paths\":[{}]}}", monitors.join(","), generation, rows.join(",")))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn m(x: i32, y: i32, primary: bool, device: &str) -> MonitorInfo {
        MonitorInfo { index: 99, x, y, w: 1920, h: 1080, primary, device: device.into(), dpi: 96 }
    }

    #[test]
    fn monitors_are_ordered_like_python() {
        let ordered = order_monitors(vec![m(1920, 0, false, "B"), m(-1920, 0, false, "C"), m(0, 0, true, "A"), m(0, -1080, false, "D")]);
        let names: Vec<_> = ordered.iter().map(|m| m.device.as_str()).collect();
        assert_eq!(names, ["A", "C", "D", "B"]); // primary, then by x (-1920, 0, 1920)
        assert_eq!(ordered.iter().map(|m| m.index).collect::<Vec<_>>(), [0, 1, 2, 3]);
        // equal positions keep their enumeration order (Python's sort is stable)
        let tied = order_monitors(vec![m(0, 0, false, "X"), m(0, 0, false, "Y")]);
        assert_eq!(tied[0].device, "X");
    }

    fn snap(rows: &[(&str, i32, i32, i32, i32, bool, u32)]) -> Snapshot {
        Snapshot { monitors: rows.iter().map(|r| (r.0.to_string(), r.1, r.2, r.3, r.4, r.5, r.6)).collect() }
    }

    #[test]
    fn topology_changes_are_classified() {
        let a = snap(&[("A", 0, 0, 1920, 1080, true, 96), ("B", 1920, 0, 1920, 1080, false, 96)]);
        assert_eq!(classify(&a, &a, 1), Change::None);
        let scaled = snap(&[("A", 0, 0, 1920, 1080, true, 96), ("b", 1920, 0, 2560, 1440, false, 144)]);
        assert_eq!(classify(&a, &scaled, 1), Change::Reconfigured);
        let one = snap(&[("A", 0, 0, 1920, 1080, true, 96)]);
        assert_eq!(classify(&a, &one, 1), Change::Count { before: 2, after: 1 });
        let swapped = snap(&[("A", 0, 0, 1920, 1080, true, 96), ("C", 1920, 0, 1920, 1080, false, 96)]);
        assert_eq!(classify(&a, &swapped, 1), Change::Replaced);
    }

    #[test]
    fn pin_refuses_a_different_target() {
        assert!(check_pin(None, "x").is_ok());
        assert!(check_pin(Some("x"), "x").is_ok());
        assert!(check_pin(Some("x"), "y").is_err());
    }

    #[test]
    fn exactly_one_match_is_required() {
        assert_eq!(only(vec![7], "x"), Ok(7));
        assert!(only(Vec::<u8>::new(), "x").is_err());
        assert!(only(vec![1, 2], "x").is_err());
    }
}
