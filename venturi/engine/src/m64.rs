//! The `.m64` movie codec: a 0x400-byte Mupen64 header, then four bytes a frame
//! (big-endian buttons, stick x, stick y).

use std::fs::{self, File};
use std::io::{BufWriter, Write};
use std::path::Path;

use anyhow::Result;
use sm64_binds::GamePad;

pub use objective_scattershot::util::{load_m64 as read_m64_pads, parse_m64};

/// Bytes of the movie header; the inputs follow.
pub const HEADER_LEN: usize = 0x400;

/// The header of a movie of `frames` frames from power-on, with the ROM CRC and country
/// code of the running game version (the movie's version stamp).
fn header(frames: u32) -> [u8; HEADER_LEN] {
    let mut hdr = [0u8; HEADER_LEN];
    hdr[0..4].copy_from_slice(b"M64\x1a");
    hdr[4..8].copy_from_slice(&3u32.to_le_bytes()); // version 3
    hdr[0x0C..0x10].copy_from_slice(&frames.to_le_bytes()); // VIs
    hdr[0x15] = 1; // 1 controller
    hdr[0x18..0x1C].copy_from_slice(&frames.to_le_bytes()); // input samples
    hdr[0x1C] = 2; // start from power-on
    hdr[0x20..0x24].copy_from_slice(&1u32.to_le_bytes()); // controller 1 present
    let rom_name = b"SUPER MARIO 64";
    hdr[0xC4..0xC4 + rom_name.len()].copy_from_slice(rom_name);
    // The ROM header's CRC1 and country code ('E' US, 'J' JP).
    let (crc, country) = match obrrt_core::version::current() {
        obrrt_core::Version::Us => (0x635A2BFFu32, 0x0045u16),
        obrrt_core::Version::Jp => (0x4EAA3D0Eu32, 0x004Au16),
    };
    hdr[0xE4..0xE8].copy_from_slice(&crc.to_le_bytes());
    hdr[0xE8..0xEA].copy_from_slice(&country.to_le_bytes());
    hdr
}

/// Writes `pads` as a movie, through a temporary file renamed into place. Creates the
/// directory if needed.
pub fn write_m64_pads(path: &str, pads: &[GamePad]) -> Result<()> {
    if let Some(parent) = Path::new(path).parent()
        && !parent.as_os_str().is_empty()
    {
        fs::create_dir_all(parent)?;
    }
    let tmp = format!("{path}.tmp");
    let mut f = BufWriter::new(File::create(&tmp)?);
    f.write_all(&header(pads.len() as u32))?;
    for p in pads {
        let [hi, lo] = p.button.to_be_bytes();
        f.write_all(&[hi, lo, p.stick_x as u8, p.stick_y as u8])?;
    }
    f.flush()?;
    drop(f);
    fs::rename(&tmp, path)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_written_movie_reads_back() -> Result<()> {
        let pads = vec![GamePad::new(0x8000, -128, 127), GamePad::new(0x2010, 0, -1), GamePad::new(0, 5, 0)];
        let path = std::env::temp_dir().join(format!("venturi_m64_{}/out.m64", std::process::id()));
        write_m64_pads(path.to_str().unwrap(), &pads)?;
        let bytes = fs::read(&path)?;
        let back = read_m64_pads(path.to_str().unwrap())?;
        fs::remove_dir_all(path.parent().unwrap())?;
        assert_eq!(bytes.len(), HEADER_LEN + 4 * pads.len());
        assert_eq!((&bytes[..4], bytes[0x18], bytes[0x1C]), (&b"M64\x1a"[..], 3, 2));
        let raw = |p: &[GamePad]| p.iter().map(|p| (p.button, p.stick_x, p.stick_y)).collect::<Vec<_>>();
        assert_eq!(raw(&back), raw(&pads));
        assert_eq!(raw(&parse_m64(&bytes[HEADER_LEN..])), raw(&pads), "a headerless body too");
        Ok(())
    }
}
