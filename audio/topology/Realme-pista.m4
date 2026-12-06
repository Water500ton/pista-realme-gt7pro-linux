# SPDX-License-Identifier: BSD-3-Clause
# Realme GT7 Pro (pista / SM8750) AudioReach Topology
# MultiMedia1/2 Playback -> Secondary MI2S RX (SD1) -> Dual NXP TFA9873 Stereo Speakers
# MultiMedia3 Capture <- TX_CODEC_DMA_TX_3 <- WCD9395 SoundWire Analog Microphones
# MultiMedia4 Playback (Voice Call RX / VCPM) -> Secondary MI2S RX (Earpiece / Speakerphone)
# MultiMedia5 Capture (Voice Call TX / VCPM) <- TX_CODEC_DMA_TX_3 <- WCD9395 Analog Mics
include(`audioreach/audioreach.m4')
include(`audioreach/stream-subgraph.m4')
include(`audioreach/device-subgraph.m4')
include(`util/route.m4')
include(`util/mixer.m4')
include(`audioreach/tokens.m4')

dnl Playback MultiMedia1 (primary stereo playback with DSP volume)
STREAM_SG_PCM_ADD(audioreach/subgraph-stream-vol-playback.m4, FRONTEND_DAI_MULTIMEDIA1,
	`S16_LE', 48000, 48000, 2, 2,
	0x00004001, 0x00004001, 0x00006001, `110000')

dnl Playback MultiMedia2 (secondary stereo playback)
STREAM_SG_PCM_ADD(audioreach/subgraph-stream-vol-playback.m4, FRONTEND_DAI_MULTIMEDIA2,
	`S16_LE', 48000, 48000, 2, 2,
	0x00004002, 0x00004002, 0x00006010, `110000')

dnl Capture MultiMedia3 (built-in microphone capture)
STREAM_SG_PCM_ADD(audioreach/subgraph-stream-capture.m4, FRONTEND_DAI_MULTIMEDIA3,
	`S16_LE', 48000, 48000, 1, 2,
	0x00004003, 0x00004003, 0x00006020, `110000')

dnl Playback MultiMedia4 (cellular voice call RX via ADSP VCPM)
STREAM_SG_PCM_ADD(audioreach/subgraph-voice-rx.m4, FRONTEND_DAI_MULTIMEDIA4,
	`S16_LE', 8000, 48000, 1, 2,
	0x00004004, 0x00004004, 0x00006030, `110000')

dnl Capture MultiMedia5 (cellular voice call TX via ADSP VCPM)
STREAM_SG_PCM_ADD(audioreach/subgraph-voice-tx.m4, FRONTEND_DAI_MULTIMEDIA5,
	`S16_LE', 8000, 48000, 1, 2,
	0x00004005, 0x00004005, 0x00006040, `110000')

dnl Secondary MI2S RX Backend (data1 / SD1 -> dual TFA9873 @ 0x34, 0x35)
DEVICE_SG_ADD(audioreach/subgraph-device-i2s-playback.m4, `Secondary', SECONDARY_MI2S_RX,
	`S16_LE', 48000, 48000, 2, 2,
	LPAIF_INTF_TYPE_LPAIF, I2S_INTF_TYPE_SECONDARY, SD_LINE_IDX_I2S_SD1, DATA_FORMAT_FIXED_POINT,
	0x00004006, 0x00004006, 0x00006060, `SECONDARY_MI2S_RX')

dnl WCD9395 TX SoundWire Capture Backend (TX_CODEC_DMA_TX_3)
DEVICE_SG_ADD(audioreach/subgraph-device-codec-dma-capture.m4, `TX_CODEC_DMA_TX_3', TX_CODEC_DMA_TX_3,
	`S16_LE', 48000, 48000, 1, 2,
	LPAIF_INTF_TYPE_RXTX, CODEC_INTF_IDX_TX3, 0, DATA_FORMAT_FIXED_POINT,
	0x00004009, 0x00004009, 0x00006090)

STREAM_DEVICE_PLAYBACK_MIXER(SECONDARY_MI2S_RX, ``SECONDARY_MI2S_RX'', ``MultiMedia1'', ``MultiMedia2'', ``MultiMedia4'')
STREAM_DEVICE_PLAYBACK_ROUTE(SECONDARY_MI2S_RX, ``SECONDARY_MI2S_RX Audio Mixer'', ``MultiMedia1, stream0.logger1'', ``MultiMedia2, stream1.logger1'', ``MultiMedia4, stream3.logger1'')

STREAM_DEVICE_CAPTURE_MIXER(FRONTEND_DAI_MULTIMEDIA3, ``TX_CODEC_DMA_TX_3'')
STREAM_DEVICE_CAPTURE_ROUTE(FRONTEND_DAI_MULTIMEDIA3, ``MultiMedia3 Mixer'', ``TX_CODEC_DMA_TX_3, device120.logger1'')

STREAM_DEVICE_CAPTURE_MIXER(FRONTEND_DAI_MULTIMEDIA5, ``TX_CODEC_DMA_TX_3'')
STREAM_DEVICE_CAPTURE_ROUTE(FRONTEND_DAI_MULTIMEDIA5, ``MultiMedia5 Mixer'', ``TX_CODEC_DMA_TX_3, device120.logger1'')
