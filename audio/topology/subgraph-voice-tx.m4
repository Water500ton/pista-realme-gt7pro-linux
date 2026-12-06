# SPDX-License-Identifier: BSD-3-Clause
# AudioReach VCPM Cellular Voice Call TX Subgraph (SM8750)
# Backend (TX_CODEC_DMA_TX_3) ---Mixer---> [LOG] -> [MFC] -> [VOL_CTRL] ->
# [VOICE_TX_VTM (0x07001095)] -> [VOICE_TX_PROC (0x07001089)] ->
# [PLACEHOLDER_ENC (0x07001008)] -> [VOCODER_TX_EP (0x07001056)]
include(`audioreach/audioreach.m4') dnl
include(`util/pcm.m4') dnl
include(`audioreach/subgraph.m4') dnl
include(`audioreach/container.m4') dnl
include(`audioreach/module_mfc.m4') dnl
include(`audioreach/module_vol_ctrl.m4') dnl
include(`audioreach/module_log.m4') dnl
include(`util/mixer.m4') dnl

undefine(`PCM_PERF_MODE') dnl
undefine(`PCM_DIRECTION') dnl
undefine(`CONT_SENARIO_ID') dnl
undefine(`CONT_CAP') dnl
undefine(`CONT_POSITION') dnl
undefine(`PCM_DOMAIN_ID') dnl
undefine(`CONT_STACK_SIZE') dnl

define(`MODULE_ID_VOCODER_TX_EP', `0x07001056') dnl
define(`MODULE_ID_VOICE_TX_PROC', `0x07001089') dnl
define(`MODULE_ID_VOICE_TX_VTM', `0x07001095') dnl

define(`PCM_PERF_MODE', APM_SG_PERF_MODE_LOW_POWER) dnl
define(`PCM_DIRECTION', APM_SUB_GRAPH_DIRECTION_TX) dnl
define(`CONT_SENARIO_ID', APM_SUB_GRAPH_SID_VOICE_CALL) dnl
define(`CONT_CAP', APM_CONTAINER_TYPE_ID_GC) dnl
define(`CONT_POSITION', APM_CONT_GRAPH_POS_STREAM) dnl
define(`PCM_DOMAIN_ID', ifdef(`AR_SELECTED_PROC_DOMAIN_ID', `AR_SELECTED_PROC_DOMAIN_ID', `APM_PROC_DOMAIN_ID_ADSP')) dnl
define(`CONT_STACK_SIZE', 16000) dnl

define(`LOG_MODULE_IID', MOD_IID_START) dnl
define(`MFC_MODULE_IID', eval(MOD_IID_START + 1)) dnl
define(`VOLCTRL_MODULE_IID', eval(MOD_IID_START + 2)) dnl
define(`VTXVTM_IID', eval(MOD_IID_START + 3)) dnl
define(`VTXPROC_IID', eval(MOD_IID_START + 4)) dnl
define(`PLENC_IID', eval(MOD_IID_START + 5)) dnl
define(`VOCTX_EP_IID', eval(MOD_IID_START + 6)) dnl
define(`SG_INDEX', 1) dnl
define(`CONTAINER_INDEX', 1) dnl
define(`MOD_INDEX', 1) dnl

define(`AR_VOICE_TX_MOD',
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

define(`VOICE_TX_ROUTE',
`'
`SectionGraph."NAME_PREFIX.$1 Graph" {'
`        index STR($1)'
`        lines ['
`                "NAME_PREFIX.logger$1, , `MultiMedia'eval($2 + 1)` Mixer'"'
`                "NAME_PREFIX.mfc$1, , NAME_PREFIX.logger$1"'
`                "NAME_PREFIX.vol_ctrl$2, , NAME_PREFIX.mfc$1"'
`                "NAME_PREFIX.voice_tx_vtm$1, , NAME_PREFIX.vol_ctrl$2"'
`                "NAME_PREFIX.voice_tx_proc$1, , NAME_PREFIX.voice_tx_vtm$1"'
`                "NAME_PREFIX.placeholder_encoder$1, , NAME_PREFIX.voice_tx_proc$1"'
`                "NAME_PREFIX.vocoder_tx_ep$1, , NAME_PREFIX.placeholder_encoder$1"'
`        ]'
`}') dnl

AR_PCM_CAPTURE(PCM_DAI_ID, PCM_FORMAT, PCM_MIN_RATE, PCM_MAX_RATE, PCM_MIN_CHANNELS, PCM_MAX_CHANNELS)

AR_SUBGRAPH(SG_INDEX, PCM_DAI_ID, SG_IID_START, PCM_PERF_MODE, PCM_DIRECTION, CONT_SENARIO_ID)

AR_CONTAINER(CONTAINER_INDEX, CONT_IID_START, CONT_CAP, CONT_STACK_SIZE, CONT_POSITION, PCM_DOMAIN_ID)

AR_MODULE_LOG(MOD_INDEX, SG_INDEX, CONTAINER_INDEX, LOG_MODULE_IID, 1, 1, 1, 2, 0x000019af, 1, 0, MFC_MODULE_IID)
AR_MODULE_MFC(MOD_INDEX, SG_INDEX, CONTAINER_INDEX, MFC_MODULE_IID, 1, 1, 1, 2, VOLCTRL_MODULE_IID)
AR_MODULE_VOL_CTRL(PCM_DAI_ID, SG_INDEX, CONTAINER_INDEX, VOLCTRL_MODULE_IID, 1, 1, 1, 2, VTXVTM_IID)
AR_VOICE_TX_MOD(voice_tx_vtm1, SG_INDEX, CONTAINER_INDEX, VTXVTM_IID, MODULE_ID_VOICE_TX_VTM, 1, 1, 1, 2, VTXPROC_IID, buffer, `')
AR_VOICE_TX_MOD(voice_tx_proc1, SG_INDEX, CONTAINER_INDEX, VTXPROC_IID, MODULE_ID_VOICE_TX_PROC, 1, 1, 1, 2, PLENC_IID, buffer, `')
AR_VOICE_TX_MOD(placeholder_encoder1, SG_INDEX, CONTAINER_INDEX, PLENC_IID, MODULE_ID_PLACEHOLDER_ENCODER, 1, 1, 1, 4, VOCTX_EP_IID, encoder, `')
AR_VOICE_TX_MOD(vocoder_tx_ep1, SG_INDEX, CONTAINER_INDEX, VOCTX_EP_IID, MODULE_ID_VOCODER_TX_EP, 1, 0, 1, 0, NONE_IID, aif_out, `MultiMedia'eval(PCM_DAI_ID + 1)` Capture')

VOICE_TX_ROUTE(MOD_INDEX, PCM_DAI_ID)
