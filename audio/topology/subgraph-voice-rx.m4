# SPDX-License-Identifier: BSD-3-Clause
# AudioReach VCPM Cellular Voice Call RX Subgraph (SM8750)
# [VOCODER_RX_EP (0x07001057)] -> [PLACEHOLDER_DEC (0x07001009)] ->
# [VOICE_RX_SYNC (0x07001018)] -> [VOICE_RX_PP (0x07001074)] ->
# [VOICE_RX_PROC (0x07001088)] -> [VOICE_RX_OUT (0x07001096)] ->
# [VOL_CTRL] -> [MFC] -> [LOG] ---Mixer---> Backend (SECONDARY_MI2S_RX)
include(`audioreach/audioreach.m4') dnl
include(`util/pcm.m4') dnl
include(`audioreach/subgraph.m4') dnl
include(`audioreach/container.m4') dnl
include(`audioreach/module_mfc.m4') dnl
include(`audioreach/module_vol_ctrl.m4') dnl
include(`audioreach/module_log.m4') dnl
include(`audioreach/module_placeholder_decoder.m4') dnl
include(`util/mixer.m4') dnl

undefine(`PCM_PERF_MODE') dnl
undefine(`PCM_DIRECTION') dnl
undefine(`CONT_SENARIO_ID') dnl
undefine(`CONT_CAP') dnl
undefine(`CONT_POSITION') dnl
undefine(`PCM_DOMAIN_ID') dnl
undefine(`CONT_STACK_SIZE') dnl

define(`MODULE_ID_VOICE_RX_SYNC', `0x07001018') dnl
define(`MODULE_ID_VOCODER_RX_EP', `0x07001057') dnl
define(`MODULE_ID_VOICE_RX_PP', `0x07001074') dnl
define(`MODULE_ID_VOICE_RX_PROC', `0x07001088') dnl
define(`MODULE_ID_VOICE_RX_OUT', `0x07001096') dnl

define(`PCM_PERF_MODE', APM_SG_PERF_MODE_LOW_POWER) dnl
define(`PCM_DIRECTION', APM_SUB_GRAPH_DIRECTION_RX) dnl
define(`CONT_SENARIO_ID', APM_SUB_GRAPH_SID_VOICE_CALL) dnl
define(`CONT_CAP', APM_CONTAINER_TYPE_ID_GC) dnl
define(`CONT_POSITION', APM_CONT_GRAPH_POS_STREAM) dnl
define(`PCM_DOMAIN_ID', ifdef(`AR_SELECTED_PROC_DOMAIN_ID', `AR_SELECTED_PROC_DOMAIN_ID', `APM_PROC_DOMAIN_ID_ADSP')) dnl
define(`CONT_STACK_SIZE', 16000) dnl

define(`VOCRX_EP_IID', MOD_IID_START) dnl
define(`PLDEC_IID', eval(MOD_IID_START + 1)) dnl
define(`VSYNC_IID', eval(MOD_IID_START + 2)) dnl
define(`VRXPP_IID', eval(MOD_IID_START + 3)) dnl
define(`VRXPROC_IID', eval(MOD_IID_START + 4)) dnl
define(`VRXOUT_IID', eval(MOD_IID_START + 5)) dnl
define(`VOLCTRL_MODULE_IID', eval(MOD_IID_START + 6)) dnl
define(`MFC_MODULE_IID', eval(MOD_IID_START + 7)) dnl
define(`LOG_MODULE_IID', eval(MOD_IID_START + 8)) dnl
define(`SG_INDEX', 1) dnl
define(`CONTAINER_INDEX', 1) dnl
define(`MOD_INDEX', 1) dnl

define(`AR_VOICE_MOD',
`'
`SectionVendorTuples."NAME_PREFIX.$1_tuples" {'
`        tokens "audioreach_tokens"'
`        tuples."word.u32_data" {'
`                AR_TKN_U32_MODULE_INSTANCE_ID STR($4)'
`                AR_TKN_U32_MODULE_ID STR($5)'
`                AR_TKN_U32_MODULE_MAX_IP_PORTS STR($6)'
`                AR_TKN_U32_MODULE_MAX_OP_PORTS STR($7)'
`                AR_TKN_U32_MODULE_SRC_OP_PORT_ID STR($8)'
`                AR_TKN_U32_MODULE_DST_IN_PORT_ID STR($9)'
`                AR_TKN_U32_MODULE_SRC_INSTANCE_ID STR($4)'
`                AR_TKN_U32_MODULE_DST_INSTANCE_ID STR($10)'
`        }'
`}'
`'
`SectionData."NAME_PREFIX.$1_data" {'
`        tuples "NAME_PREFIX.$1_tuples"'
`}'
`'
`SectionWidget."NAME_PREFIX.$1" {'
`        index "1"'
`        type STR($11)'
`        no_pm "true"'
`        ifelse($12, `', `', `stream_name STR($12)')'
`        subseq "10"'
`        data ['
`                "NAME_PREFIX.sub_graph$2_data"'
`                "NAME_PREFIX.container$3_data"'
`                "NAME_PREFIX.$1_data"'
`        ]'
`}') dnl

define(`VOICE_RX_ROUTE',
`'
`SectionGraph."NAME_PREFIX.$2 Graph" {'
`        index STR($2)'
`        lines ['
`                "NAME_PREFIX.placeholder_decoder$2, , NAME_PREFIX.vocoder_rx_ep$2"'
`                "NAME_PREFIX.voice_rx_sync$2, , NAME_PREFIX.placeholder_decoder$2"'
`                "NAME_PREFIX.voice_rx_pp$2, , NAME_PREFIX.voice_rx_sync$2"'
`                "NAME_PREFIX.voice_rx_proc$2, , NAME_PREFIX.voice_rx_pp$2"'
`                "NAME_PREFIX.voice_rx_out$2, , NAME_PREFIX.voice_rx_proc$2"'
`                "NAME_PREFIX.vol_ctrl$1, , NAME_PREFIX.voice_rx_out$2"'
`                "NAME_PREFIX.mfc$2, , NAME_PREFIX.vol_ctrl$1"'
`                "NAME_PREFIX.logger$2, , NAME_PREFIX.mfc$2"'
`        ]'
`}') dnl

AR_PCM_PLAYBACK(PCM_DAI_ID, `PCM_FORMAT', PCM_MIN_RATE, PCM_MAX_RATE, PCM_MIN_CHANNELS, PCM_MAX_CHANNELS)

AR_SUBGRAPH(SG_INDEX, PCM_DAI_ID, SG_IID_START, PCM_PERF_MODE, PCM_DIRECTION, CONT_SENARIO_ID)

AR_CONTAINER(CONTAINER_INDEX, CONT_IID_START, CONT_CAP, CONT_STACK_SIZE, CONT_POSITION, PCM_DOMAIN_ID)

AR_VOICE_MOD(vocoder_rx_ep1, SG_INDEX, CONTAINER_INDEX, VOCRX_EP_IID, MODULE_ID_VOCODER_RX_EP, 0, 1, 3, 2, PLDEC_IID, aif_in, `MultiMedia'eval(PCM_DAI_ID + 1)` Playback')
AR_MODULE_PLACEHOLDER_DECODER(MOD_INDEX, SG_INDEX, CONTAINER_INDEX, PLDEC_IID, 1, 1, 1, 2, PCM_INTERLEAVED, VSYNC_IID)
AR_VOICE_MOD(voice_rx_sync1, SG_INDEX, CONTAINER_INDEX, VSYNC_IID, MODULE_ID_VOICE_RX_SYNC, 1, 1, 1, 2, VRXPP_IID, buffer, `')
AR_VOICE_MOD(voice_rx_pp1, SG_INDEX, CONTAINER_INDEX, VRXPP_IID, MODULE_ID_VOICE_RX_PP, 1, 1, 1, 2, VRXPROC_IID, buffer, `')
AR_VOICE_MOD(voice_rx_proc1, SG_INDEX, CONTAINER_INDEX, VRXPROC_IID, MODULE_ID_VOICE_RX_PROC, 1, 1, 1, 2, VRXOUT_IID, buffer, `')
AR_VOICE_MOD(voice_rx_out1, SG_INDEX, CONTAINER_INDEX, VRXOUT_IID, MODULE_ID_VOICE_RX_OUT, 1, 1, 1, 2, VOLCTRL_MODULE_IID, buffer, `')
AR_MODULE_VOL_CTRL(PCM_DAI_ID, SG_INDEX, CONTAINER_INDEX, VOLCTRL_MODULE_IID, 1, 1, 1, 2, MFC_MODULE_IID)
AR_MODULE_MFC(MOD_INDEX, SG_INDEX, CONTAINER_INDEX, MFC_MODULE_IID, 1, 1, 1, 2, LOG_MODULE_IID)
AR_MODULE_LOG(MOD_INDEX, SG_INDEX, CONTAINER_INDEX, LOG_MODULE_IID, 1, 1, 1, 2, 0x000019af, 1, 0, NONE_IID)
STREAM_PLAYBACK_MIXER(PCM_DAI_ID, SG_INDEX)
VOICE_RX_ROUTE(PCM_DAI_ID, MOD_INDEX)
