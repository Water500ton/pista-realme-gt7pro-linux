# Mainline Linux 7.3.6 for Realme GT7 Pro (`pista` / RMX5010)

> **Language / 语言**: English | [简体中文](README_zh.md)

Mainline **Linux 7.3.6 (ARM64)** kernel bring-up, device tree, drivers, and boot tooling for the **Realme GT7 Pro (`pista`, RMX5010, Qualcomm Snapdragon 8 Elite / SM8750 / Pakala)**, designed to boot via the companion single-slot VAB-safe UEFI ([pista-realme-gt7pro-uefi](https://github.com/Water500ton/pista-realme-gt7pro-uefi)).

All features listed below as working have been verified on real Realme GT7 Pro hardware running **Debian GNU/Linux (`forky/sid`) + KDE Plasma 6 (Wayland / KWin) + Mesa 26** over Wi-Fi 7 iSCSI.

---

## Hardware Status

| Subsystem | Component | Status | Notes |
| --- | --- | --- | --- |
| **SoC / CPU** | Snapdragon 8 Elite (8x Oryon, SM8750) | Working | All 8 cores online, 14.2 GiB usable RAM, SCMI DVFS (`scmi-cpufreq` 3.53 GHz / 4.09+ GHz), `qcom-tsens` thermal |
| **Display (Native KMS)** | DPU 12.0 + DSI0 + Samsung Eco² OLED Plus `AB849_P_1_A0022` | Working | **1264×2780 @ 120Hz**, DSC 1.2 (10bpc→8bpp, 2 slices/pkt), zero-copy with Adreno 830, native MIPI DCS backlight, boot-time DSI PHY/PLL & clock-refcount corruption fix (`patches/0002` + `0003`); BOE `AB849_P_3` selectable via `panel_realme_ab849.boe_p3=1` |
| **GPU** | Adreno 830 (`0x44050000`, `msm`) | Working | GMU v5.1.25 + Mesa 26 Freedreno/Turnip, devfreq up to 1100 MHz (`simple_ondemand` / `performance`), thermal cooling (requires user's own device-signed `gen80000_zap.mbn`) |
| **Touchscreen** | Synaptics S3910 (`syna_tcm2` on SPI4) | Working | Multi-touch verified in Weston & KDE Plasma 6 |
| **Wi-Fi 7** | Qualcomm FastConnect 7900 / WCN7860 (`peach`, PCI `17cb:110e`) | Working | `ath12k_wifi7`, runtime read-only firmware staging from device `modem_a` |
| **USB (Device & Host OTG)** | M31 eUSB2 + DWC3 OTG (`xHCI` + CDC NCM Gadget) + `ucsi_glink` + Oplus Auto 5V VBUS Boost | Working | Dual-role Type-C (`peripheral` default `usb0` `172.16.42.1/24` + automatic `host` switch on plug-in with cold-socket 5.1V / 1.5A VBUS boost via `qcom_battmgr` `usb_register_notify()`; verified with 500GB 2.5" external HDD over UAS @ **43.3 MB/s**). *Hardware note: GT7 Pro Type-C is physically USB 2.0 only (`usb_qmp_dp_phy` disabled in stock DTB; no USB 3.x / DP Alt-Mode).* |
| **Storage** | UFS (`ufshcd-qcom`) + iSCSI (`iscsi_tcp`) | Working | Read-only stock partition access + remote iSCSI rootfs |
| **Keys / RTC** | PMK8550 PON Power + Vol+ (`pon_pwrkey` / `pon_resin`), PM8550 GPIO6 Vol- (`gpio-keys`), PM8xxx RTC | Working | Power, Volume Up, and Volume Down all verified in KDE Plasma 6 (`POWER_RESET_QCOM_PON` + `KEYBOARD_GPIO`) |
| **Audio (Speakers & Dual Mic)** | ADSP AudioReach (`q6apm`), Secondary MI2S (`SD1`) + Dual NXP `TFA9873` (`0x34`/`0x35`), SoundWire `WCD9395` (`AMIC1` + `AMIC5`) | Working | Stereo speakers & dual internal microphones (stereo 48 kHz capture + full-duplex) verified via ALSA & PipeWire / KDE Plasma 6 (`Built-in Audio Stereo Speakers` / `Internal Microphones`), using in-kernel `qcom_pd_mapper`, `Realme-pista.m4` topology, UCM2, and user's own device-signed `adsp.mbn`/`adsp_dtb.mbn` |
| **Bluetooth 6.0** | Qualcomm FastConnect 7900 / WCN7860 (`Ganges 2.0`, `0x40210200`) on `uart14` @ 8 Mbps | Working | `btqca` + `hci_uart` (`patches/0008` PeriSS baudrate `0x31`/`0x34` + `gngbtfw20.mbn`/`gngbtnv20.bin`), BlueZ 5.88 + KDE Plasma 6 `bluedevil` + PipeWire `libspa-0.2-bluetooth` (Classic/BLE/A2DP/HFP/LE Audio/HIDP/UHID), real device scan verified |
| **Battery / Charging** | ADSP `charger_pd` (`pmic_glink` + `qcom_battmgr`) + Oplus hardware fuel gauge (`OEM_READ_BUFFER`) | Working | Real SOC %, 2S 6500 mAh (~25.2 Wh) capacity, hardware SOH health %, cycle count, temperature, charging/discharging hotplug notifications, **18W USB-PD (9V/2A)** fast charging, and automatic cold-socket **5V OTG VBUS boost** verified in UPower & KDE Plasma 6 |
| **Flashlight / Torch LED** | PM8550 Flash LED (`pm8550_flash`, `leds-qcom-flash`) | Working | Single populated white channel (`led-sources = <1>`) exposed at `/sys/class/leds/white:flash` (`0..255` -> `0..500 mA` torch, up to `1500 mA` / `1280 ms` flash strobe) |
| **Hardware Video Codec** | Qualcomm Iris VPU 3.5 (`qcom,sm8750-iris` + `videocc`) | Working | `/dev/video0` hardware decoder (**H.264 / HEVC / VP9 / AV1**, NV12/P010/UBWC) and `/dev/video1` hardware encoder (**H.264 / HEVC**); end-to-end V4L2 M2M encode+decode loopback verified with user's own device-signed `vpu35_4v.mbn` |
| **IR Blaster** | QUPv3 `spi5` (`gpio53` MOSI) + PM8550 `L9B` (`2.504V`) + `ir-spi` | Working | Raw 38 kHz LIRC transmitter at `/dev/lirc0` + touch-friendly GTK3 GUI [`ir/pista-remote.py`](ir/pista-remote.py) preloaded with verified Xiaomi TV / Mi Box codes & Flipper-IRDB `.ir` import; verified on real Xiaomi TV |
| **Sensors (ADSP SSC)** | `fastrpc` (`/dev/fastrpc-adsp-secure`) + patched `hexagonrpcd` + `libssc` + `iio-sensor-proxy` | Working | Live **Accelerometer** (`BMI26x`), **Proximity** (`TCS3720`), **Magnetometer** (`AK09919`), and **Compass / Rotation Vector** (`rotv`) streaming via ADSP SSC & `iio-sensor-proxy` (`monitor-sensor` + KDE Plasma 6 auto-rotate); requires user's own device sensor registry/configs staged read-only from `persist`/`vendor_a`/`odm_a`/`dsp_a` |
| **NPU (Hexagon V79 CDSP)** | `remoteproc_cdsp` (`qcom,sm8650-cdsp-pas`) + `nsp_noc` + `fastrpc` (`/dev/fastrpc-cdsp`) | Working | Hexagon **V79** (`0x8c79`), **6× 128-byte HVX** vector engines, **8 MiB VTCM** SRAM, 9 SMMU compute context banks, and **Unsigned PD** compute verified end-to-end via DMA-BUF (`fastrpc_shell_unsigned_3`); requires user's own device-signed `cdsp.mbn`/`cdsp_dtb.mbn` + `dsp_a/cdsp/` |
| **5G Modem (MPSS + IPA v5.5 + ModemManager + DSDS & Voice)** | `remoteproc_mpss` + SM8750 **IPA v5.5** (in-kernel QMI auto-DPM + `DEVTYPE=wwan`) + `ModemManager` + `pista-imsd` (VoLTE/VoNR) + `pista-voiced` (AudioReach VCPM) | Working (Voice / MM handoff pending live test) | **5G NR SA (`n78` 100 MHz)** & **4G LTE** live data (**28.8 ms** RTT, QMAPv5 HW aggregation & checksum offload) and **dual physical USIM slots** verified in RAM-only EFS/NV sandbox (`/var/lib/pista-rmtfs`, never writes UFS). Upstream IPA driver adds in-kernel QMI DPM embedded port auto-open (`ipa.auto_dpm=1`) and `DEVTYPE=wwan` for native **ModemManager** takeover alongside `77-mm-pista-qcom-soc.rules`, `pista-mpss-boot.service`, and `ModemManager-qmi-dsds-hotswap.patch` (fixing MM 1.24.x DSDS false SIM-swap). Includes AudioReach VCPM voice kernel driver (`patches/0013`), voice topology (`MultiMedia4/5`), UCM2 `VoiceCall.conf`, `pista-imsd`, `pista-voiced`, and 3-tab Dual-SIM/Dialer GUI (offline build & unit tests passing; awaiting live call verification). |
| **Camera (All 4 Sensors + Dual Closed-Loop AF + Computational ISP)** | SM8750 **CAMSS** (`csid-980`, `vfe-gen4`, CSIPHY v2.3.0 D-PHY 4-lane & **native C-PHY 3-trio**) + `camcc` + `cambistmclkcc` + `cci0`/`cci1` + PM8010M/N + **Sony IMX906** (50MP Main Wide, C-PHY) + **AK7377** AF VCM, **Sony IMX882 / LYT-600** (50MP 3× Periscope Telephoto, C-PHY) + **AK7316** AF VCM, **Sony IMX355** (8MP Ultrawide, D-PHY), **Sony IMX471** (16MP Front, D-PHY) | Working | All 4 sensors verified live via `v4l2-ctl`, **`libcamera v0.7.2` + Adreno 830 GPU SoftISP** with **per-sensor calibrated tuning YAMLs** (`BlackLevel` + multi-CCT 3×3 CCMs on all 4 sensors @ **30 fps** rear / **58 fps** front), PipeWire (`libspa-0.2-libcamera`), and 4-lens touch-friendly GTK3 camera app [`camera/pista-camera`](camera/pista-camera) featuring **factory EEPROM-calibrated closed-loop autofocus** (~0.6s pipelined BAF-style CDAF/CAF + Tap-to-Focus + MF slider) and a full **computational photography ISP** ([`camera/pista_photo_isp.py`](camera/pista_photo_isp.py): **3f/6f MFNR** burst denoise with FFT alignment & motion rejection, **3-EV bracketing Laplacian Pyramid Mertens HDR**, **per-unit factory 17×13 EEPROM LSC**, **Local Tone Mapping + Filmic S-curve**, **YCbCr chroma denoise + halo-free multi-scale ASF**, and full smartphone EXIF). Zero proprietary firmware required. |
| **Thermal (Official `24600` Horae)** | `qcom-spmi-adc5-gen3` + `qcom-spmi-adc-tm5-gen3` + `pista-thermald` | Working | 6 PMK8550/PM8550 board thermistors (`xo-therm`, `sys-therm-2/4/5/6/7`), kernel safety trips (`gpuss0..7` 5-step `96/100/104/107/112°C`, CPU `95.5°C`, `sys-therm-2` `55/58°C`), and userspace Horae shell-temp daemon [`thermal/pista-thermald`](thermal/pista-thermald) + [`thermal/pista-thermalctl`](thermal/pista-thermalctl) supporting `balanced`, **`gt`** *(default)*, and `bench` profiles |
| **Haptics / NFC** | PMIH0108 HV-Haptics, NXP NFC | WIP | Not yet enabled |

---

## Repository Layout

```text
├── configs/
│   └── pista_defconfig                                        # Minimal savedefconfig for Linux 7.3.6
├── dts/qcom/
│   └── sm8750-realme-pista.dts                                # Standalone readable copy of board DTS
├── drivers/
│   ├── gpu/drm/panel/panel-realme-ab849.c                     # AB849 1264x2780 120Hz DSC OLED panel driver
│   └── input/touchscreen/syna_tcm2{,.h,_spi.c}                # Synaptics S3910 TCM2 SPI touchscreen driver
├── sound/
│   └── soc/codecs/tfa9874.c                                   # Dual NXP TFA9873/TFA9874 Class-D speaker amp driver
├── audio/
│   ├── topology/{Realme-pista,subgraph-voice-rx,subgraph-voice-tx}.m4  # AudioReach HiFi + VCPM voice call (MultiMedia4/5) topology sources
│   └── ucm2/Qualcomm/sm8750/pista/{Realme-pista,HiFi,VoiceCall}.conf   # ALSA UCM2 profiles (Speakers, Dual Mic, Earpiece/Speakerphone Voice Call)
├── bluetooth/
│   ├── pista-bt-bdaddr.sh                                     # Deterministic persistent BDADDR helper (from /etc/machine-id)
│   ├── pista-bt-bdaddr.service                                # Systemd oneshot unit for automatic public-addr config
│   └── 99-pista-bt-bdaddr.rules                               # Udev trigger on hci0 add
├── ir/
│   ├── pista-remote.py                                        # Touch-friendly GTK3 IR remote GUI (Xiaomi TV preset + Flipper .ir + torch)
│   ├── pista-remote.desktop                                   # Desktop launcher entry
│   └── 99-pista-hw.rules                                      # Udev permissions for /dev/lirc0 & /sys/class/leds/white:flash
├── sensors/
│   ├── hexagonrpcd-pista.patch                                # Upstream hexagonrpc patch (/odm/etc/sensor/config map + non-fatal extended RPC)
│   ├── 79-pista-sensors.rules                                 # Udev rule enabling ssc-accel/light/proximity/compass in iio-sensor-proxy
│   ├── hexagonrpcd-override.conf                              # Systemd drop-in (/dev/fastrpc-adsp-secure + /var/lib/pista-sensors/)
│   └── iio-sensor-proxy-override.conf                         # Systemd drop-in ordering iio-sensor-proxy after hexagonrpcd
├── modem/
│   ├── rmtfs-override.conf                                    # EFS-safe RAM-only sandboxed rmtfs systemd drop-in (never writes UFS EFS)
│   ├── 77-mm-pista-qcom-soc.rules                             # Udev rules pairing rmnet_ipa0 with ModemManager qcom-soc plugin
│   ├── pista-mpss-boot.service                                # Systemd oneshot booting MPSS after rmtfs/tqftpserv & before ModemManager
│   ├── ModemManager-override.conf                             # Systemd ordering drop-in for ModemManager & MPSS/QRTR
│   ├── ModemManager-qmi-dsds-hotswap.patch                    # Upstream ModemManager 1.24.x fix for DSDS dual-active false SIM-swap
│   ├── pista_qmi.py                                           # Shared pure-Python QRTR/QMI library (UIM DSDS, WDS/NAS/VOICE/IMSA/IMSS/IMSDCM)
│   ├── pista-imsd.{py,service}                                # 81voltd-compatible Dual-SIM VoLTE/VoNR IMSDCM (QRTR service 770) daemon
│   ├── pista-voiced.{py,service}                              # Unified ModemManager + QMI voice controller & AudioReach VCPM audio router
│   ├── pista-cellular.py                                      # ModemManager-first + QMI-fallback Dual-SIM 5G/4G daemon & CLI
│   ├── pista-cellular-gui.py                                  # Touch-friendly 3-tab GTK3 GUI (Dual-SIM & 5G / Voice Dialer / Settings)
│   ├── pista-cellular.{service,desktop,sudoers}               # Systemd unit, desktop launcher, and scoped NOPASSWD sudoers rules
├── camera/
│   ├── pista-camera                                           # Touch-friendly GTK3 + GStreamer libcamera Camera App (4 lenses + AF + MFNR/HDR modes)
│   ├── pista_photo_isp.py                                     # Computational photography ISP (MFNR, 3-EV Mertens HDR, 17x13 LSC, LTM, ANR/ASF, EXIF)
│   ├── pista_isp_profiles.json                                # 17x13 golden RGB lens shading & optical metadata profiles for all 4 lenses
│   ├── ipa/{imx906,imx882,imx355,imx471}.yaml                 # Calibrated libcamera Simple SoftISP YAMLs (BlackLevel + multi-CCT 3x3 CCMs)
│   ├── pista-camera.desktop                                   # Desktop launcher ("相机" / "Camera")
│   ├── 99-pista-camera.rules                                  # Udev permissions for /dev/dma_heap/* & /dev/udmabuf (non-root GPU SoftISP)
│   └── install.sh                                             # Installs libcamera YAMLs, PipeWire SPA, pista-camera, ISP engine & EEPROM calibration
├── patches/                                                   # Clean patch series against upstream Linux 7.3.6
│   ├── 0001-arm64-dts-qcom-sm8750-add-realme-pista-and-adreno830.patch
│   ├── 0002-drm-msm-sm8750-adreno830-dsc-and-qtb500-fixes.patch
│   ├── 0003-drm-panel-add-realme-ab849-dsc-oled-panel-driver.patch
│   ├── 0004-input-touchscreen-add-synaptics-tcm2-s3910-spi-driver.patch
│   ├── 0005-wifi-ath12k-pwrseq-add-wcn7860-peach-support.patch
│   ├── 0006-asoc-codecs-add-nxp-tfa9873-tfa9874-speaker-amp-driver.patch
│   ├── 0007-power-supply-qcom_battmgr-add-realme-pista-gauge-and-pd18w.patch
│   ├── 0008-bluetooth-btqca-hci_qca-add-ganges-2.0-wcn7860-support.patch
│   ├── 0009-net-ipa-add-sm8750-ipa-v5.5-and-qmi-smem-tlv-support.patch
│   ├── 0010-media-camss-add-sm8750-camera-camcc-pinctrl-and-imx471-support.patch
│   ├── 0011-media-camss-i2c-add-sm8750-cphy-3trio-imx906-and-imx882-support.patch
│   ├── 0012-media-i2c-ak7375-add-ak7377-and-ak7316-vcm-support.patch
│   └── 0013-asoc-qcom-qdsp6-add-audioreach-voice-call-vcpm-support.patch
├── boot/
│   ├── cmdline.txt                                            # UEFI boot kernel command line
│   ├── init                                                   # Initramfs init (USB NCM + Wi-Fi 7 + iSCSI switch_root)
│   ├── pista-wifi.sh                                          # Read-only WCN7860 firmware stager from phone modem_a
│   ├── pista-iscsi.conf.example                               # Template for Wi-Fi / iSCSI settings
│   └── pack_esp_fat16.py                                      # Builds 100 MiB UFS-4K-native FAT16 ESP for recovery_b
├── scripts/
│   ├── apply_patches.sh                                       # Applies patches/0001..0012 to Linux 7.3.6
│   ├── build_kernel.sh                                        # Builds ARM64 Image.efi, pista.dtb, and modules
│   ├── pista-install-pkgs.sh                                  # Cross-distro (Ubuntu/Debian/Fedora) dependency installer
│   └── pista-setup-firmware.sh                                # Stages device firmware, udev/systemd units, & thermald
├── thermal/
│   ├── pista-thermald                                         # Official GT7 Pro (24600) Horae shell-temperature thermal daemon
│   ├── pista-thermalctl                                       # CLI to inspect/switch thermal profile (balanced | gt | bench)
│   ├── pista-thermald.service                                 # Systemd service unit for pista-thermald
│   └── pista-thermal.conf                                     # Thermal profile config (default MODE=gt)
└── tools/
    ├── pista-kvm-recv.py                                      # Phone uinput USB gaming keyboard/mouse receiver
    └── pista-kvm-send.py                                      # Host evdev -> TCP sender (ScrollLock / RCtrl+RAlt)
```

---

## Key Technical Fixes Included

1. **SM8750 QTB500 Warm-Reset Workaround (`msm_mdss.c`)**: Reads `mdp_hf_qtb` (`0x017d0000`) on `msm_mdss_enable()` before the first DSI command-mode DMA fetch, preventing the SM8750 display SMMU TBU wedge (`cmd dma tx failed, ret=-110`) after warm `reboot`.
2. **DSC 1.2 10bpc→8bpp 2-Slices-Per-Packet (`dsi_host.c` + `panel-realme-ab849.c`)**: Uses `CMD_DST_FORMAT_RGB888` when DSC is active on an `RGB101010` panel, programs `DSI_COMMAND_COMPRESSION_MODE_CTRL2_STREAM0_SLICE_WIDTH(bytes_per_pkt)`, and enables `MIPI_DSI_MODE_DSC_ALL_SLICES_IN_PKT` so both 632px horizontal slices pack cleanly into one 1264-byte packet per line.
3. **Clean Shutdown on Wi-Fi iSCSI Root (`boot/init`)**: Launches `@wpa_supplicant` and `@iscsid` using systemd's `@` `argv[0]` Root Storage Daemon convention so `systemd-shutdown` never tears down Wi-Fi before remounting `/` read-only.
4. **OBS Studio Preview & Hardware Encoding Tip**: Launch OBS with `MESA_LOADER_DRIVER_OVERRIDE=zink obs` (Adreno 830 Turnip Vulkan backend) to eliminate Wayland PipeWire UBWC preview flicker, and select Custom Output (FFmpeg) with `h264_v4l2m2m` or `hevc_v4l2m2m` (`NV12`) for VPU 3.5 hardware encoding.
5. **SM8750 IPA v5.5 (`patches/0009` + `dts/qcom/sm8750-realme-pista.dts`)**: Adds SM8750 GSI endpoints (`AP_LAN_RX` ch14/ep17, `AP_MODEM_RX` ch1/ep24, `MODEM_AP_RX` ch7/ep22), SM8750 non-overlapping IPA SRAM partitions, and the three SM8750 `QMI_IPA_INIT_MODEM_DRIVER_REQ` TLVs (`0x23` `hw_filter_stats`, `0x24` `ipa_smem_info`, `0x25` `smem_info`, req size 197) needed to prevent MPSS `IPA_SMEM_ALLOC_EX` assertion on handshake.
6. **WCN7860 / MPSS Shared SMPS Coexistence (`sm8750-realme-pista.dts`)**: Raises `vreg_s4d_0p85`/`vreg_s5f_0p85` (`876 mV`), `vreg_s7i_1p2` (`1312 mV`), `vreg_s3g_1p8` (`1864 mV` HPM), `vreg_s1d_0p97` (`976 mV`), and `vreg_l1f_0p88` (HPM) to match stock `wlan_peach` requirements so MPSS RF bringup never browns out `1c00000.pcie` (WCN7860 Wi-Fi 7).
7. **SM8750 Camera Subsystem & TLMM I2C Strong Pull-Up (`patches/0010` + `sm8750-realme-pista.dts`)**: Adds `.i2c_pull_bit = 13` to `pinctrl-sm8750.c` (`PINGROUP`) and sets `bias-pull-up = <2200>` on `cci0_0_default` (`gpio113`/`gpio114`) so 1 MHz CCI0 I2C0 works reliably with IMX355; maps `vreg_l3i_0p88` as the 0.9V supply for CSIPHY2 & CSIPHY4 (while CSIPHY0/1/3/5 use `vreg_l1f_0p88`); binds `cci1` to `cci1_0` only to avoid conflicting with right speaker amp reset on `gpio164`; sets `37.5 MHz` assigned clocks on `cci0`/`cci1`; adds OF match + `vdig`/`vio` supplies + `V4L2_SEL_TGT_CROP` fix to `imx471.c`; and binds each async sensor independently in `camss.c`.
8. **Native SM8750 MIPI C-PHY 3-Trio & PM8010N `smpd1` 1100 mV Ceiling Fix (`patches/0011` + `sm8750-realme-pista.dts`)**: Adds full 3-trio MIPI C-PHY support (`V4L2_MBUS_CSI2_CPHY`, `bus-type = <1>`) to `qcom-camss` (`camss-csid-980.c` `CSI2_RX_CFG0_PHY_TYPE_SEL = BIT(24)`, SM8750 CSIPHY v2.3.0 3PH `0x1000=0x01` reset-enter / `0x108c=0x0e` / `0x1014=0x2a` / 1.5–2.0 Gsps CDR & settle / `0x1000=0x0e` reset-exit sequence, and `csiphy_timer` rate clamping), plus clean V4L2 subdev drivers for Sony IMX906 (50MP main wide, `1634.4 Msps`) and Sony IMX882 / LYT-600 (50MP 3× periscope telephoto, `1632.0 Msps`). Crucially, on Realme GT7 Pro (`pista`), `PM8010N` `VIN_L1_L2` is parented in AOP VRM to `smpd1` (`vreg_s1d_0p97`, hardware max `1100 mV`) rather than `smpi7`; setting `vdd-l1-l2-supply = <&vreg_s1d_0p97>` and `vreg_l1n_1p1 = 1096000 uV` (exact `pmic5_nldo502` 8 mV step `<= 1100 mV`) prevents AOP `ERR_FATAL` hard reset (`PS_HOLD`) when powering IMX882 `vdig` (whereas SM8750 MTP's `1104000 uV` exceeds `smpd1`'s 1100 mV ceiling by 4 mV).

9. **Closed-Loop VCM Autofocus (`patches/0012` + `camera/pista-camera`)**: Extends mainline `ak7375.c` with `asahi-kasei,ak7377` (`cci0_i2c1 @ 0x0c`, `vreg_l3n_2p8` 2.8V, IMX906 main wide) and `asahi-kasei,ak7316` (`cci1_i2c0 @ 0x2d`, `vreg_l7n_3p1` 3.1V, IMX882 3× periscope telephoto, including its setting-mode unlock init `0xae=0x3b -> 0x09=0x00 -> 0xae=0x00`, center `512` park, and anti-shock stepping), linked via `lens-focus` for `libcamera` discovery. `pista-camera --calibrate-eeprom` reads each unit's factory `GT24P128G` (`0x50`, offsets `0x0092..0x0097`) macro/infinity/middle DAC calibration into `/etc/pista-camera-af.json` to drive a Qualcomm BAF-inspired dual-band (Tenengrad + Modified Laplacian) 2-frame pipelined coarse/fine parabolic autofocus engine with Continuous AF, Tap-to-Focus, and calibrated Manual Focus.
10. **Boot-Time DSI PHY/PLL Flicker & Clock-Refcount Fix (`patches/0002` + `patches/0003`)**: Keeps Samsung's proprietary `0x9e` PPS command identical to DPU/`0x0a` PPS (`slice_height = 20`) instead of a mismatched hardcoded PPS, serializes panel prepare/unprepare and defers `MIPI_DCS_SET_DISPLAY_ON` until after `enable()`, and updates `dsi_phy_7nm.c` to power on DSI PHY runtime PM/regulators during probe while enabling DIGTOP/REFGEN with clean lock-fail teardown — eliminating intermittent boot-time screen corruption and clock refcount warnings.
11. **Official Realme GT7 Pro (`24600`) 2-Layer Horae Thermal Control (`patches/0001` + `configs/pista_defconfig` + `thermal/`)**: Enables `CONFIG_QCOM_SPMI_ADC5_GEN3=m` + `CONFIG_QCOM_SPMI_ADC_TM5_GEN3=m` to expose 6 board thermistors (`xo-therm-thermal`, `sys-therm-2/4/5/6/7`), aligns `gpuss0..7-thermal` to 5 progressive OPP trips (`96/100/104/107/112°C` + `120/125°C` critical) and CPU clusters to `95.5°C` with a `sys-therm-2` (`55/58°C`) hardware failsafe, and runs the official `24600` Horae shell-temperature fitting curve and hysteresis gears (`tempGear -1..20`) in `pista-thermald`. Inspect live shell/board temperatures or switch modes anytime with `sudo pista-thermalctl status` and `sudo pista-thermalctl set <balanced|gt|bench>` (default: `gt`).

---

## Building from Upstream Linux 7.3.6

### Prerequisites
- `clang`, `lld`, `llvm-objcopy`, `llvm-strip` (`LLVM=1` ARM64 cross-toolchain)
- `bc`, `bison`, `flex`, `python3`, `patch`, `cpio`, `gzip`

### 1. Fetch, Patch, and Build
```bash
wget https://cdn.kernel.org/pub/linux/kernel/v7.x/linux-7.3.6.tar.xz
tar -xf linux-7.3.6.tar.xz

./scripts/apply_patches.sh ./linux-7.3.6
./scripts/build_kernel.sh ./linux-7.3.6 ./build
```

Outputs are placed in `./build/`:
- `build/Image.efi`
- `build/pista.dtb`
- `build/modules/lib/modules/7.3.6/`

### 2. Firmware Requirements (Not Redistributed)
This repository intentionally contains **no proprietary firmware blobs**. You must provide firmware from your own device and upstream `linux-firmware`:

- **WCN7860 Wi-Fi 7**: `boot/pista-wifi.sh` automatically mounts your phone's own `modem_a` partition **read-only** at boot and stages `amss.bin`, `phy_ucode20.elf`, `tmel_peach_20.elf`, `aux_ucode.bin`, `board.bin`, and `regdb.bin` into `/lib/firmware/ath12k/WCN7860/hw2.0/`.
- **Adreno 830 GPU**:
  - `qcom/gen80000_sqe.fw`, `qcom/gen80000_gmu.bin`, `qcom/gen80000_aqe.fw` from upstream `linux-firmware`.
  - Device-signed `qcom/gen80000_zap.mbn` extracted read-only from your own GT7 Pro `vendor_a` image (`/vendor/firmware_mnt` or `super` -> `vendor_a` EROFS).
- **ADSP AudioReach, Stereo Speakers & Dual Microphones**:
  - Device-signed `qcom/sm8750/realme/pista/adsp.mbn` and `adsp_dtb.mbn` squashed from `adsp.mdt/.b*` and `adsp_dtb.mdt/.b*` inside your own GT7 Pro `modem_a` partition.
  - Compile `audio/topology/Realme-pista.m4` against `linux-msm/audioreach-topology` with `m4` + `alsatplg` (or `libatopology`) to `/lib/firmware/qcom/sm8750/Realme-pista-tplg.bin`.
  - Install `audio/ucm2/Qualcomm/sm8750/pista/{Realme-pista,HiFi}.conf` under `/usr/share/alsa/ucm2/Qualcomm/sm8750/pista/` and symlink `/usr/share/alsa/ucm2/conf.d/sm8750/Realme-GT7Pro-pista-RE6018L1.conf`.
- **WCN7860 / Ganges 2.0 Bluetooth 6.0**:
  - Extract `gngbtfw20.mbn` and `gngbtnv20.bin` (and any `gngbtnv20.b*`) read-only from your own GT7 Pro `bluetooth_a` partition (`/dev/disk/by-partlabel/bluetooth_a`, VFAT `image/`) into `/lib/firmware/qca/`.
  - Install `bluetooth/pista-bt-bdaddr.sh` -> `/usr/local/sbin/`, `bluetooth/pista-bt-bdaddr.service` -> `/etc/systemd/system/`, and `bluetooth/99-pista-bt-bdaddr.rules` -> `/etc/udev/rules.d/` to automatically configure a persistent public BD address on boot.
- **Qualcomm Iris VPU 3.5 Hardware Video Codec**:
  - Extract device-signed `vpu35_4v.mbn` read-only from your own GT7 Pro `vendor_a` image (`super` -> `vendor_a` EROFS `/firmware/vpu35_4v.mbn`) to `/lib/firmware/qcom/sm8750/realme/pista/vpu35_4v.mbn`.
- **IR Blaster & Rear Flashlight GUI (`ir/pista-remote.py`)**:
  - Install `ir/99-pista-hw.rules` -> `/etc/udev/rules.d/`, `ir/pista-remote.py` -> `/usr/local/bin/pista-remote`, and `ir/pista-remote.desktop` -> `/usr/share/applications/` (requires `python3-gi` / GTK3; no root needed for users in the `video` group).
- **ADSP SSC Sensors (`sensors/`)**:
  - Extract your own device's sensor files read-only into `/var/lib/pista-sensors/`: `persist/sensors/registry/registry/*` -> `sensors/registry/`, `vendor_a/etc/sensors/config/*` + `odm_a/etc/sensor/config/*` -> `sensors/config/`, `vendor_a/etc/sensors/sns_reg_config` -> `sensors/sns_reg.conf`, `dsp_a/adsp/*` -> `dsp/adsp/`, and populate `socinfo/{hw_platform=MTP,soc_id=618,revision=2.0}`.
  - Build upstream `linux-msm/hexagonrpc` with `sensors/hexagonrpcd-pista.patch` (adds `/odm/etc/sensor/config` virtual mapping and keeps the FastRPC listener alive on SM8750 extended method IDs such as method 36), and install `sensors/79-pista-sensors.rules`, `sensors/hexagonrpcd-override.conf`, and `sensors/iio-sensor-proxy-override.conf`.
- **Hexagon V79 NPU (CDSP)**:
  - Squash `cdsp.mdt/.b*` and `cdsp_dtb.mdt/.b*` read-only from your own GT7 Pro `modem_a` partition into `/lib/firmware/qcom/sm8750/realme/pista/cdsp.mbn` and `cdsp_dtb.mbn`, and extract `dsp_a/cdsp/*` (`fastrpc_shell_3`, `fastrpc_shell_unsigned_3`, etc.) into `/usr/lib/qcom/cdsp/`. Add your user to the `fastrpc` group for non-root access to `/dev/fastrpc-cdsp`.
- **5G Modem (MPSS + IPA v5.5 — EFS-Safe Sandbox)**:
  - Squash `modem.mdt/.b*`, `modem_dtb.mdt/.b*`, and `ipa_fws.mdt/.b*` read-only from `modem_a` into `/lib/firmware/qcom/sm8750/realme/pista/`, copy `modem_pr/`, `modem_oem/`, `pakala/`, `modemr.jsn` for `tqftpserv`, and copy `modemst1`, `modemst2`, `fsg`, `fsc` (plus `oplusstanvbk_a` -> `oem_stanvbk` and `oplusdycnvbk` -> `oem_dycnvbk` for full RF online calibration) read-only into `/var/lib/pista-rmtfs/` (with symlinks `modem_fs1 -> modemst1`, `modem_fs2 -> modemst2`, `modem_fsg -> fsg`, `modem_fsc -> fsc`).
  - Install `modem/rmtfs-override.conf` -> `/etc/systemd/system/rmtfs.service.d/override.conf` (runs `rmtfs -o /var/lib/pista-rmtfs -r` so Android's UFS EFS/NV partitions are never touched).
  - Install the CLI/daemon & touch-friendly GTK3 GUI: `modem/pista-cellular.py` -> `/usr/local/bin/pista-cellular`, `modem/pista-cellular-gui.py` -> `/usr/local/bin/pista-cellular-gui`, `modem/pista-cellular.service` -> `/etc/systemd/system/`, `modem/pista-cellular.desktop` -> `/usr/share/applications/`, and `modem/pista-cellular.sudoers` -> `/etc/sudoers.d/pista-cellular` (`chmod 0440`). Launch **5G 蜂窝网络** from the application menu (or run `sudo pista-cellular --default-route` in a terminal) to automatically start MPSS, enable 5G NR / 4G LTE, and dial QMAPv5 data on `rmnet_ipa0` -> `rmnet_data0` without disturbing Wi-Fi / LAN iSCSI routes.
- **Camera (All 4 Sensors: IMX906 + IMX882 + IMX355 + IMX471 — Zero Proprietary Blobs)**:
  - Run `sudo ./camera/install.sh` on the phone to install `libcamera-tools`, `libspa-0.2-libcamera` (PipeWire camera integration), `gstreamer1.0-libcamera`, `gstreamer1.0-gtk3`, `/etc/udev/rules.d/99-pista-camera.rules` (enables non-root `/dev/dma_heap/system` access for Adreno 830 GPU SoftISP), and the 4-lens touch-friendly portrait camera app `/usr/local/bin/pista-camera` (**相机** / **Camera**).

### 3. VAB-Safe Booting (Important Safety Notice)
The Realme GT7 Pro uses Android 15 Virtual A/B (VAB):
- **NEVER switch A/B slots** and **NEVER overwrite `recovery_a`**.
- Pack your 100 MiB UFS-4K-native FAT16 ESP (`\boot\IMAGE.EFI`, `\boot\INITRD.IMG`, `\boot\PISTA.DTB`, `\boot\CMDLINE.TXT`) using `boot/pack_esp_fat16.py` and flash it **only to the inactive `recovery_b` partition**:
  ```bash
  fastboot flash recovery_b esp_recovery_b.img
  fastboot boot Mu-pista-android.img
  ```

---

## Credits & References
- Upstream Linux kernel & `linux-msm` / Freedreno / `ath12k` contributors
- SM8750 OnePlus 13 (`dodge`) mainline bring-up references for Adreno 830 catalog, WCN7860 `ath12k`, and SM8750 QTB500 / RGB101010+DSC insights
- Companion UEFI project: [pista-realme-gt7pro-uefi](https://github.com/Water500ton/pista-realme-gt7pro-uefi)

## License
Kernel patches, device tree, and drivers are licensed under **GPL-2.0-only** unless otherwise noted in individual file headers.
