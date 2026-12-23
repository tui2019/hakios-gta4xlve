# hakios-gta4xlve

HakiOS device package for the **Samsung Galaxy Tab S6 Lite (2022) Wi-Fi (`SM-P613` / `gta4xlve`)**, Qualcomm **SM7125** (Snapdragon 720G / `atoll`, Adreno 618, 4 GB RAM, UFS 2.1).

Target OS: **iPadOS 27** (`arm64e` lowered via HakiOS `pacstrip` + EL0 fallback, booted from UFS storage — no GPT repartitioning required).

## Hardware Map (Verified)

| Subsystem | Hardware | Status in Package |
|---|---|---|
| SoC | SM7125 (2× A76 + 6× A55, ARMv8.2-A, GIC-500, vtimer INTID 19) | `soc.dtsi` + `vtimer_intid=19` |
| GPU | Adreno 618 (legacy GMU, `0x5000000`, ZAP `0x93b15000`) | `gpu-a618` wired (`gpu=0` default until verified on hardware) |
| Display | 10.4" BOE TV104WUM LCD (`1200×2000 @ 60Hz`, FB `0x9c000000`, ISL98608 bias) | ABL continuous-splash FB |
| Buttons & RTC | PM6150 PON (`0x008`), PM6150L Vol-Up (`0x4c7`), PM6150 RTC (`0x060`) | `buttons-pmic`, `rtc` |
| Touch | Himax HX83102E over SPI6 (`0xa80000`, CS 62, IRQ 9, RST 32) | Planned driver |
| S Pen | Wacom W9019 EMR over I2C7 (`0xa84000 @ 0x54`, IRQ 66, FWE 67) | Planned Apple Pencil HID driver |
| Audio | Dual TAS2562 (`i2c0 @ 0x4c/0x4d`, QUIN_MI2S_RX SD1) + WCD9380 | Planned |
| Battery / FG | Silicon Mitus SM5714 (`i2c4 @ 0x49/0x71`) | Planned |
| Wi-Fi / BT | WCN3990 (MPSS) + WCN3991 (UART3) | Planned (`sm7150_mpss.c` / `bt_uart.c`) |

## Samsung ABL Boot & Zero-Repartitioning Layout

- **Keep TWRP / Lineage Recovery untouched in `recovery`:**
  - Flash `boot-gta4xlve.img` (OpenDuet + `loader.efi` + XNU) to **`boot`** and `dtbo-gta4xlve-fixups.img` (685 bytes, `/__fixups__`) to **`dtbo`**.
  - Normal power-on boots iPadOS 27; **Power + Volume Up** enters TWRP / Lineage Recovery anytime for ADB, backups, or restoring Android.
- **Zero GPT repartitioning / zero FRP risk:**
  - Never modify GPT, `efs`, `sec_efs`, `persist`, `modemst1/2`, or `steady`/`persistent` (FRP).
  - Existing **`super` (8.28 GiB)** holds the read-only iPadOS 27 APFS system + cryptexes (`/dev/ufs_super`); existing **`userdata` (49 GiB)** holds writable `/private/var`.
- **ABL `libufdt` requirement:** `tools/mk-samsung-boot.py` compiles the base DTB with `dtc -@ -p 4096` (`/__symbols__` + 4 KiB slack) and builds `dtbo-gta4xlve-fixups.img` from `dtbo/overlay-gta4xlve-fixups.dts` (`/__fixups__`).

## Usage with `tui2019/hakios-xnu-kernel` (`gta4xlve` branch)

```sh
tools/device.py add --from https://github.com/tui2019/hakios-gta4xlve.git
tools/boards.py check
tools/boards.py doctor gta4xlve
```

No Apple files, IPSWs, Samsung firmware blobs, or device dumps are stored in this repository.
