use std::io::{self, IsTerminal, Write};
use std::sync::atomic::{AtomicBool, Ordering};

#[cfg(test)]
static PROGRESS_ENABLED: AtomicBool = AtomicBool::new(false);
#[cfg(not(test))]
static PROGRESS_ENABLED: AtomicBool = AtomicBool::new(true);

pub fn set_progress_enabled(enabled: bool) {
    PROGRESS_ENABLED.store(enabled, Ordering::Relaxed);
}

pub fn progress_enabled() -> bool {
    if !PROGRESS_ENABLED.load(Ordering::Relaxed) {
        return false;
    }
    if let Ok(v) = std::env::var("FURPKG_QUIET") {
        if v.trim() == "1" || v.eq_ignore_ascii_case("true") {
            return false;
        }
    }
    true
}

pub fn is_tty() -> bool {
    io::stderr().is_terminal()
}

pub fn format_bytes(bytes: u64) -> String {
    const KIB: f64 = 1024.0;
    const MIB: f64 = 1024.0 * 1024.0;
    const GIB: f64 = 1024.0 * 1024.0 * 1024.0;
    let b = bytes as f64;
    if b >= GIB {
        format!("{:.2} GiB", b / GIB)
    } else if b >= MIB {
        format!("{:.1} MiB", b / MIB)
    } else if b >= KIB {
        format!("{:.1} KiB", b / KIB)
    } else {
        format!("{bytes} B")
    }
}

pub fn render_bar(percent: u8, width: usize) -> String {
    let pct = percent.min(100) as usize;
    let filled = (pct * width) / 100;
    let empty = width.saturating_sub(filled);
    format!("[{}{}]", "#".repeat(filled), "-".repeat(empty))
}

pub fn emit_line(msg: &str) {
    if !progress_enabled() {
        return;
    }
    let mut err = io::stderr();
    let _ = writeln!(err, "{msg}");
    let _ = err.flush();
}

pub fn emit_inplace(msg: &str) {
    if !progress_enabled() || !is_tty() {
        return;
    }
    let mut err = io::stderr();
    let _ = write!(err, "\r\x1b[2K{msg}");
    let _ = err.flush();
}

pub fn finish_line(msg: &str) {
    if !progress_enabled() {
        return;
    }
    let mut err = io::stderr();
    if is_tty() {
        let _ = writeln!(err, "\r\x1b[2K{msg}");
    } else {
        let _ = writeln!(err, "{msg}");
    }
    let _ = err.flush();
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn format_bytes_and_bar_rendering() {
        assert_eq!(format_bytes(512), "512 B");
        assert_eq!(format_bytes(2048), "2.0 KiB");
        assert_eq!(format_bytes(5 * 1024 * 1024), "5.0 MiB");
        assert_eq!(render_bar(0, 10), "[----------]");
        assert_eq!(render_bar(50, 10), "[#####-----]");
        assert_eq!(render_bar(100, 10), "[##########]");
        assert_eq!(render_bar(150, 10), "[##########]");
    }
}
