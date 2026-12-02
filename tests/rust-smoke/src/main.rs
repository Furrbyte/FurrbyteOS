use std::fs;
use std::process;
use std::thread;

fn main() {
    let os_release = fs::read_to_string("/etc/os-release").unwrap_or_else(|e| {
        eprintln!("failed to read /etc/os-release: {e}");
        process::exit(1);
    });

    let os_id = os_release
        .lines()
        .find_map(|line| line.strip_prefix("ID="))
        .unwrap_or("unknown")
        .trim_matches('"')
        .to_string();

    if os_id != "furrbyte" {
        eprintln!("unexpected OS ID: {os_id}");
        process::exit(1);
    }

    let mut handles = Vec::new();
    for idx in 0u32..4 {
        handles.push(thread::spawn(move || (idx + 1) * 1000));
    }
    let sum: u32 = handles.into_iter().map(|h| h.join().expect("thread join")).sum();

    let mut hasher = crc32fast::Hasher::new();
    hasher.update(format!("furrbyte-rust:{os_id}:{sum}").as_bytes());
    let crc = hasher.finalize();

    println!(
        "FURRBYTE_RUST_SMOKE_OK os={} threads=4 sum={} crc32={:08x}",
        os_id, sum, crc
    );
}
