// SPDX-License-Identifier: GPL-2.0-only
/*
 * Realme GT7 Pro (pista) AB849 1264x2780 120Hz DSC Command-Mode OLED Panel Driver
 * Supports both Samsung (AB849_P_1_A0022, DA=0x08) and BOE (AB849_P_3, DA=0x48)
 * with automatic MIPI DCS ID (0xDA) detection.
 */

#include <linux/backlight.h>
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/mod_devicetable.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/regulator/consumer.h>

#include <drm/display/drm_dsc.h>
#include <drm/display/drm_dsc_helper.h>
#include <drm/drm_mipi_dsi.h>
#include <drm/drm_modes.h>
#include <drm/drm_panel.h>
#include <drm/drm_probe_helper.h>

static bool boe_p3;
module_param(boe_p3, bool, 0444);
MODULE_PARM_DESC(boe_p3, "Use BOE AB849_P_3 init sequence instead of Samsung AB849_P_1_A0022");

struct panel_realme_ab849 {
	struct drm_panel panel;
	struct mipi_dsi_device *dsi;
	struct drm_dsc_config dsc;
	struct regulator_bulk_data supplies[3];
	struct gpio_desc *enable_gpio;
	struct gpio_desc *reset_gpio;
	struct mutex lock;
	bool enabled;
	bool is_boe_p3;
};

static inline struct panel_realme_ab849 *to_panel_realme_ab849(struct drm_panel *panel)
{
	return container_of(panel, struct panel_realme_ab849, panel);
}

static void panel_ab849_reset(struct panel_realme_ab849 *ctx)
{
	gpiod_set_value_cansleep(ctx->reset_gpio, 0);
	msleep(10);
	gpiod_set_value_cansleep(ctx->reset_gpio, 1);
	msleep(10);
	gpiod_set_value_cansleep(ctx->reset_gpio, 0);
	msleep(30);
}

static int panel_ab849_p1_on(struct panel_realme_ab849 *ctx,
			     const struct drm_dsc_picture_parameter_set *pps)
{
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };
	u8 pps_cmd[1 + sizeof(*pps)];

	BUILD_BUG_ON(sizeof(*pps) != 128);
	pps_cmd[0] = 0x9e;
	memcpy(&pps_cmd[1], pps, sizeof(*pps));

	ctx->dsi->mode_flags |= MIPI_DSI_MODE_LPM;

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf1, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd0, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x38, 0xd4);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd4, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf1, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_usleep_range(&dsi_ctx, 2000, 3000);
	/* Keep Samsung proprietary 0x9e PPS identical to DPU/0x0a PPS (slice_height = 20) */
	mipi_dsi_dcs_write_buffer_multi(&dsi_ctx, pps_cmd, sizeof(pps_cmd));
	mipi_dsi_usleep_range(&dsi_ctx, 2000, 3000);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x9d, 0x01);
	mipi_dsi_dcs_exit_sleep_mode_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 120);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf1, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x38, 0xd4);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd4, 0x1e, 0x1e, 0x1e, 0x1e, 0x1e, 0x1e, 0x1e, 0x1e, 0x1e, 0x1e);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd0, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf1, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x35, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x2a, 0x00, 0x00, 0x04, 0xef);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x2b, 0x00, 0x00, 0x0a, 0xdb);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0xd8, 0xd5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd5, 0x03);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0xc0, 0xd5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd5, 0x06, 0x10);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x02, 0xb1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb1, 0xbf, 0xbf, 0xcf, 0xff);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x06, 0xb1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb1, 0x50);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_usleep_range(&dsi_ctx, 2000, 3000);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe2, 0x00, 0x80, 0x22, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x90, 0xe4, 0x00, 0x00, 0x00, 0x11, 0x80, 0x00, 0x00, 0x11, 0x80, 0x00, 0x00, 0x11, 0x80, 0x00, 0x00, 0x11, 0x80, 0x00, 0x02, 0x00, 0x14, 0x00, 0x00, 0x0b, 0xb8, 0x00, 0x0a, 0x00, 0xa6, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0x04, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x00, 0x04, 0x00, 0x00, 0x27, 0x10, 0xff, 0xff, 0xd8, 0xf0, 0x10, 0x00, 0x00, 0x00, 0x0a, 0x01, 0x04, 0x06, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00);
	mipi_dsi_usleep_range(&dsi_ctx, 2000, 3000);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x53, 0x20);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x51, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfc, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0xc6, 0xd5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd5, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x04, 0xf4);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf4, 0x0a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0xdb, 0xd5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd5, 0x0b, 0xb0, 0x0c, 0x30);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0xe8, 0xd5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd5, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x60, 0x00, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0xa9, 0xe4);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe4, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0xf4, 0xe4);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe4, 0x22);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x65, 0xe4);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe4, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfc, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x79, 0xb3);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb3, 0x06);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x02, 0xc5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc5, 0x27);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x1b, 0xb1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb1, 0x72, 0x92, 0x2b, 0x6d, 0x80, 0xce, 0xa5, 0xd6, 0xab, 0xff, 0x10, 0x00, 0x00, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x20, 0xb1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb1, 0x73, 0x5c, 0xd6, 0xab);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x4a, 0xe1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe1, 0x1f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x4b, 0xe1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe1, 0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x10);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x55, 0xe1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe1, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x6b, 0xe1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe1, 0x0c, 0x0c, 0x0c, 0x0c, 0x0c, 0x0c, 0x0c, 0x0c, 0x0c, 0x0c);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x75, 0xe1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe1, 0xff);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);

	return dsi_ctx.accum_err;
}

static int panel_ab849_p1_off(struct panel_realme_ab849 *ctx)
{
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };

	ctx->dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf1, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd0, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x38, 0xd4);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd4, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf1, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_enter_sleep_mode_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 120);

	return dsi_ctx.accum_err;
}

static int panel_ab849_p3_on(struct panel_realme_ab849 *ctx)
{
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };

	ctx->dsi->mode_flags |= MIPI_DSI_MODE_LPM;

	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc8, 0x62);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x07);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x8a, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x8b, 0x11, 0xe0);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x81, 0x00, 0x00, 0x00, 0x00, 0x00, 0x12, 0x00, 0x00, 0xab, 0x30, 0x80, 0x0a, 0xdc, 0x04, 0xf0, 0x00, 0x14, 0x02, 0x78, 0x02, 0x78, 0x02, 0x00, 0x02, 0x57, 0x00, 0x20, 0x01, 0xf8, 0x00, 0x08, 0x00, 0x0d, 0x05, 0x7a, 0x04, 0x4f, 0x18, 0x00, 0x10, 0xe0, 0x07, 0x10, 0x20, 0x00, 0x06, 0x0f, 0x0f, 0x33, 0x0e, 0x1c, 0x2a, 0x38, 0x46, 0x54, 0x62, 0x69, 0x70, 0x77, 0x79, 0x7b, 0x7d, 0x7e, 0x02, 0x02, 0x22, 0x00, 0x2a, 0x40, 0x2a, 0xbe, 0x3a, 0xfc, 0x3a, 0xfa, 0x3a, 0xf8, 0x3b, 0x38, 0x3b, 0x78, 0x3b, 0xb6, 0x4b, 0xb6, 0x4b, 0xf4, 0x4b, 0xf4, 0x6c, 0x34, 0x84, 0x74, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x21);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa4, 0x18);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x13);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfb, 0x18, 0x27);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd4, 0x1a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x2d);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xda, 0x06);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x0b);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd1, 0x88);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd2, 0x04);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd3, 0x8b);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd4, 0x03);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd6, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xdc, 0x17);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe4, 0x17);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x0c);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x80, 0x00, 0x00, 0x40, 0x04, 0x10, 0x0d, 0x00, 0x25, 0x00, 0x10, 0x00, 0x55, 0x3e, 0xfc);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x2d);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf2, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x83, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x84, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x85, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x86, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x5a, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x5b, 0x80);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x02);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc0, 0x03);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x2d);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xec, 0x01, 0xaf, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x93, 0xa0, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x94, 0xc4, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x95, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x96, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xed, 0xd5, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xee, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x97, 0x02);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb1, 0x03);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x98, 0x05, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x99, 0x0b, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x9a, 0x17, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x9b, 0x77, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa0, 0x01, 0x01, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa1, 0x02, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb2, 0x02);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb3, 0x05);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb4, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb5, 0x11);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xba, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xbb, 0x01, 0x02);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x02);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x00, 0x80, 0x00, 0x10, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xbc, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfb, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x0c);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x83, 0x00, 0x00, 0x80, 0x1a, 0x00, 0x11, 0x10, 0x10, 0x00, 0x0f, 0x00, 0x00, 0x3e, 0xfc);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x0b);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xed, 0x80, 0x00, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xee, 0x03);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xef, 0x7a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x03, 0x7a, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf1, 0x00, 0x64, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf6, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf7, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf8, 0xff);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf9, 0x33, 0xc0, 0xc0, 0x33, 0xc0, 0xc0, 0x33, 0xc0);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfa, 0x00, 0x64, 0x64, 0x00, 0x64, 0x64, 0x00, 0x64);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa1, 0x00, 0x03);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x0a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd8, 0x00, 0x00, 0x00, 0x80);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xd9, 0x19, 0x4f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x0b);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf9, 0x00, 0x00, 0x00, 0x00, 0x00, 0xd3);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x31);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa0, 0xa1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x49);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xe0, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x53);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x80, 0x0f, 0x40);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x85, 0xcc, 0xe1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x5e, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x60, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x61, 0x07);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x35, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x53, 0x20);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x10);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x8f, 0xc8, 0x7c, 0x00, 0x42, 0x00, 0x80, 0x10, 0x00, 0x5a, 0x00, 0x59, 0x58, 0x00, 0x40, 0x1f, 0x00, 0x0d, 0x08, 0x00, 0x05, 0x03, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x24);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa5, 0x0f, 0xff, 0x0f, 0xfe, 0x0d, 0xbb, 0x0b, 0x1a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa6, 0x07, 0x52, 0x04, 0x8b, 0x04, 0x8a, 0x04, 0x76);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa7, 0x03, 0xe6, 0x02, 0xcb, 0x01, 0xe1, 0x01, 0x7d);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa8, 0x01, 0x19, 0x00, 0xb5, 0x00, 0x01, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xa9, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xaa, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xab, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x29);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x93, 0x0f, 0xff, 0x0f, 0xfe, 0x0d, 0xbb, 0x0b, 0x1a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x94, 0x07, 0x52, 0x04, 0x8b, 0x04, 0x8a, 0x04, 0x76);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x95, 0x03, 0xe6, 0x02, 0xcb, 0x01, 0xe1, 0x01, 0x7d);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x96, 0x01, 0x19, 0x00, 0xb5, 0x00, 0x01, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x97, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x98, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x99, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x9a, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x4f, 0x31);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x1e);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x80, 0x89);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x85, 0x10);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x9a, 0x3f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x9b, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x94, 0x00, 0x00, 0x23, 0x00, 0x68, 0xcf, 0x12, 0x58, 0x03, 0x23, 0xd0, 0xbf, 0x46, 0xd0, 0x03, 0x78, 0x58, 0xcf, 0xac, 0x68, 0x23, 0x0e, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x95, 0x00, 0x00, 0x12, 0x00, 0x46, 0x9c, 0x11, 0x14, 0xae, 0x23, 0x6a, 0x48, 0x45, 0x48, 0x6a, 0x68, 0xae, 0x14, 0x9b, 0x9c, 0x46, 0xdf, 0x12, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x96, 0xfd, 0xf3, 0xe6, 0xcd, 0xb3, 0x9a, 0x80, 0x66, 0x4d, 0x33, 0x1a, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x97, 0x00, 0x29, 0xcc, 0x13, 0x98, 0x30, 0x46, 0xc8, 0x60, 0x79, 0xf8, 0x90, 0xbc, 0x28, 0xc0, 0xef, 0x58, 0xf0);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x1f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc0, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x6e, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x1e);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc0, 0x10);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc1, 0x70, 0x9c, 0xc1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc2, 0xff, 0xff, 0xff, 0x61, 0x36, 0x63, 0x46, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc5, 0x44, 0x00, 0x00, 0x44, 0x00, 0x00, 0x44, 0x00, 0x00, 0x33, 0xfe, 0xf7, 0x32, 0x72, 0x77, 0x11, 0xa7, 0x6c, 0x11, 0x3b, 0x08, 0x00, 0xc1, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc6, 0x44, 0x00, 0x00, 0x21, 0x00, 0x00, 0x00, 0x80);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc7, 0x44, 0x00, 0x00, 0x33, 0x8b, 0x17, 0x21, 0x19, 0x58, 0x11, 0x55, 0x50, 0x10, 0x22, 0xd8, 0x00, 0x99, 0x59, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc8, 0x44, 0x00, 0x00, 0x32, 0x00, 0x00, 0x01, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc9, 0x30);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x1f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc0, 0x08);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc2, 0xff, 0xff, 0xff, 0xab, 0xea, 0xff, 0xff, 0xff, 0xfc, 0xfc, 0xff, 0xfc, 0xfc, 0xfc, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x24);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x80, 0x04);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x81, 0x8b);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x82, 0x0f);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x83, 0xfe);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x84, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x95, 0xff);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x96, 0x09);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x97, 0xd3);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x98, 0x02);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x99, 0x78);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x1e);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc0, 0x10);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc1, 0x70, 0x9c, 0xc1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc2, 0xff, 0xff, 0xff, 0x61, 0x36, 0x63, 0x46, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x12);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x81, 0x33);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x60, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x53);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x85, 0xcc, 0xe1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x2d);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x83, 0x00, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf2, 0x00);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xff, 0x5a, 0xa5, 0x00);
	mipi_dsi_dcs_exit_sleep_mode_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 120);

	return dsi_ctx.accum_err;
}

static int panel_ab849_p3_off(struct panel_realme_ab849 *ctx)
{
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };

	ctx->dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;

	mipi_dsi_dcs_enter_sleep_mode_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 100);

	return dsi_ctx.accum_err;
}

static int panel_realme_ab849_prepare(struct drm_panel *panel)
{
	struct panel_realme_ab849 *ctx = to_panel_realme_ab849(panel);
	struct device *dev = &ctx->dsi->dev;
	struct drm_dsc_picture_parameter_set pps;
	int ret;

	mutex_lock(&ctx->lock);
	ctx->enabled = false;

	ret = regulator_bulk_enable(ARRAY_SIZE(ctx->supplies), ctx->supplies);
	if (ret < 0) {
		dev_err(dev, "Failed to enable regulators: %d\n", ret);
		mutex_unlock(&ctx->lock);
		return ret;
	}

	if (ctx->enable_gpio) {
		gpiod_set_value_cansleep(ctx->enable_gpio, 1);
		msleep(5);
	}

	panel_ab849_reset(ctx);

	/* prepare_prev_first guarantees DSI timing/DSC params are populated before prepare() */
	drm_dsc_pps_payload_pack(&pps, &ctx->dsc);

	ctx->is_boe_p3 = boe_p3;
	if (ctx->is_boe_p3)
		ret = panel_ab849_p3_on(ctx);
	else
		ret = panel_ab849_p1_on(ctx, &pps);
	if (ret < 0) {
		dev_err(dev, "Failed to initialize panel: %d\n", ret);
		goto err_power_off;
	}

	usleep_range(2000, 3000);
	ret = mipi_dsi_picture_parameter_set(ctx->dsi, &pps);
	if (ret < 0) {
		dev_err(dev, "Failed to transmit PPS: %d\n", ret);
		goto err_power_off;
	}
	usleep_range(2000, 3000);

	ret = mipi_dsi_compression_mode(ctx->dsi, true);
	if (ret < 0) {
		dev_err(dev, "Failed to enable compression mode: %d\n", ret);
		goto err_power_off;
	}

	msleep(28);
	ctx->dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;
	mutex_unlock(&ctx->lock);

	dev_info(dev, "AB849 panel prepared cleanly (%s)\n",
		 ctx->is_boe_p3 ? "AB849_P_3 (BOE)" : "AB849_P_1_A0022 (Samsung)");

	return 0;

err_power_off:
	ctx->dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;
	gpiod_set_value_cansleep(ctx->reset_gpio, 1);
	if (ctx->enable_gpio)
		gpiod_set_value_cansleep(ctx->enable_gpio, 0);
	regulator_bulk_disable(ARRAY_SIZE(ctx->supplies), ctx->supplies);
	mutex_unlock(&ctx->lock);
	return ret;
}

static int panel_realme_ab849_enable(struct drm_panel *panel)
{
	struct panel_realme_ab849 *ctx = to_panel_realme_ab849(panel);
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };

	mutex_lock(&ctx->lock);
	ctx->dsi->mode_flags |= MIPI_DSI_MODE_LPM;
	mipi_dsi_dcs_set_display_on_multi(&dsi_ctx);
	ctx->dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;
	mipi_dsi_msleep(&dsi_ctx, 20);
	if (!dsi_ctx.accum_err)
		ctx->enabled = true;
	mutex_unlock(&ctx->lock);

	return dsi_ctx.accum_err;
}

static int panel_realme_ab849_disable(struct drm_panel *panel)
{
	struct panel_realme_ab849 *ctx = to_panel_realme_ab849(panel);
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };

	mutex_lock(&ctx->lock);
	ctx->enabled = false;
	ctx->dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;
	mipi_dsi_dcs_set_display_off_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 20);
	mutex_unlock(&ctx->lock);

	return dsi_ctx.accum_err;
}

static int panel_realme_ab849_unprepare(struct drm_panel *panel)
{
	struct panel_realme_ab849 *ctx = to_panel_realme_ab849(panel);
	struct device *dev = &ctx->dsi->dev;
	int ret;

	mutex_lock(&ctx->lock);
	ctx->enabled = false;

	if (ctx->is_boe_p3)
		ret = panel_ab849_p3_off(ctx);
	else
		ret = panel_ab849_p1_off(ctx);
	if (ret < 0)
		dev_err(dev, "Failed to un-initialize panel: %d\n", ret);

	gpiod_set_value_cansleep(ctx->reset_gpio, 1);
	if (ctx->enable_gpio)
		gpiod_set_value_cansleep(ctx->enable_gpio, 0);
	regulator_bulk_disable(ARRAY_SIZE(ctx->supplies), ctx->supplies);
	mutex_unlock(&ctx->lock);

	return 0;
}

static const struct drm_display_mode panel_realme_ab849_mode = {
	.clock = (1264 + 64 + 8 + 50) * (2780 + 2 + 2 + 8) * 120 / 1000,
	.hdisplay = 1264,
	.hsync_start = 1264 + 64,
	.hsync_end = 1264 + 64 + 8,
	.htotal = 1264 + 64 + 8 + 50,
	.vdisplay = 2780,
	.vsync_start = 2780 + 2,
	.vsync_end = 2780 + 2 + 2,
	.vtotal = 2780 + 2 + 2 + 8,
	.width_mm = 71,
	.height_mm = 157,
	.type = DRM_MODE_TYPE_DRIVER | DRM_MODE_TYPE_PREFERRED,
};

static int panel_realme_ab849_get_modes(struct drm_panel *panel,
					struct drm_connector *connector)
{
	return drm_connector_helper_get_modes_fixed(connector, &panel_realme_ab849_mode);
}

static const struct drm_panel_funcs panel_realme_ab849_panel_funcs = {
	.prepare = panel_realme_ab849_prepare,
	.enable = panel_realme_ab849_enable,
	.disable = panel_realme_ab849_disable,
	.unprepare = panel_realme_ab849_unprepare,
	.get_modes = panel_realme_ab849_get_modes,
};

static int panel_realme_ab849_bl_update_status(struct backlight_device *bl)
{
	struct panel_realme_ab849 *ctx = bl_get_data(bl);
	u16 brightness = backlight_get_brightness(bl);
	int ret;

	/* Serialize against prepare/disable/unprepare so boot backlight restores never corrupt DSI init */
	mutex_lock(&ctx->lock);
	if (!ctx->enabled) {
		mutex_unlock(&ctx->lock);
		return 0;
	}

	ctx->dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;
	ret = mipi_dsi_dcs_set_display_brightness_large(ctx->dsi, brightness);
	mutex_unlock(&ctx->lock);

	return ret;
}

static const struct backlight_ops panel_realme_ab849_bl_ops = {
	.update_status = panel_realme_ab849_bl_update_status,
};

static struct backlight_device *
panel_realme_ab849_create_backlight(struct panel_realme_ab849 *ctx)
{
	struct device *dev = &ctx->dsi->dev;
	const struct backlight_properties props = {
		.type = BACKLIGHT_RAW,
		.brightness = 1800,
		.max_brightness = 3502,
	};

	return devm_backlight_device_register(dev, dev_name(dev), dev, ctx,
					      &panel_realme_ab849_bl_ops, &props);
}

static int panel_realme_ab849_probe(struct mipi_dsi_device *dsi)
{
	struct device *dev = &dsi->dev;
	struct panel_realme_ab849 *ctx;
	int ret;

	ctx = devm_drm_panel_alloc(dev, struct panel_realme_ab849, panel,
				   &panel_realme_ab849_panel_funcs,
				   DRM_MODE_CONNECTOR_DSI);
	if (IS_ERR(ctx))
		return PTR_ERR(ctx);

	mutex_init(&ctx->lock);

	ctx->supplies[0].supply = "vddio";
	ctx->supplies[1].supply = "vci";
	ctx->supplies[2].supply = "vdd";
	ret = devm_regulator_bulk_get(dev, ARRAY_SIZE(ctx->supplies), ctx->supplies);
	if (ret < 0)
		return dev_err_probe(dev, ret, "Failed to get regulators\n");

	ctx->enable_gpio = devm_gpiod_get_optional(dev, "enable", GPIOD_OUT_HIGH);
	if (IS_ERR(ctx->enable_gpio))
		return dev_err_probe(dev, PTR_ERR(ctx->enable_gpio),
				     "Failed to get enable-gpios\n");

	ctx->reset_gpio = devm_gpiod_get(dev, "reset", GPIOD_OUT_LOW);
	if (IS_ERR(ctx->reset_gpio))
		return dev_err_probe(dev, PTR_ERR(ctx->reset_gpio),
				     "Failed to get reset-gpios\n");

	ctx->dsi = dsi;
	mipi_dsi_set_drvdata(dsi, ctx);

	dsi->lanes = 4;
	dsi->format = MIPI_DSI_FMT_RGB101010;
	dsi->mode_flags = MIPI_DSI_MODE_NO_EOT_PACKET |
			  MIPI_DSI_CLOCK_NON_CONTINUOUS |
			  MIPI_DSI_MODE_DSC_ALL_SLICES_IN_PKT;

	ctx->panel.prepare_prev_first = true;

	ctx->panel.backlight = panel_realme_ab849_create_backlight(ctx);
	if (IS_ERR(ctx->panel.backlight))
		return dev_err_probe(dev, PTR_ERR(ctx->panel.backlight),
				     "Failed to create backlight\n");

	drm_panel_add(&ctx->panel);

	dsi->dsc = &ctx->dsc;
	ctx->dsc.dsc_version_major = 1;
	ctx->dsc.dsc_version_minor = 2;
	ctx->dsc.slice_height = 20;
	ctx->dsc.slice_width = 632;
	ctx->dsc.slice_count = 2;
	ctx->dsc.convert_rgb = true;
	ctx->dsc.bits_per_component = 10;
	ctx->dsc.bits_per_pixel = 8 << 4;
	ctx->dsc.block_pred_enable = true;

	ret = mipi_dsi_attach(dsi);
	if (ret < 0) {
		drm_panel_remove(&ctx->panel);
		return dev_err_probe(dev, ret, "Failed to attach to DSI host\n");
	}

	return 0;
}

static void panel_realme_ab849_remove(struct mipi_dsi_device *dsi)
{
	struct panel_realme_ab849 *ctx = mipi_dsi_get_drvdata(dsi);
	int ret;

	ret = mipi_dsi_detach(dsi);
	if (ret < 0)
		dev_err(&dsi->dev, "Failed to detach from DSI host: %d\n", ret);

	drm_panel_remove(&ctx->panel);
}

static const struct of_device_id panel_realme_ab849_of_match[] = {
	{ .compatible = "realme,pista-ab849" },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, panel_realme_ab849_of_match);

static struct mipi_dsi_driver panel_realme_ab849_driver = {
	.probe = panel_realme_ab849_probe,
	.remove = panel_realme_ab849_remove,
	.driver = {
		.name = "panel-realme-ab849",
		.of_match_table = panel_realme_ab849_of_match,
	},
};
module_mipi_dsi_driver(panel_realme_ab849_driver);

MODULE_DESCRIPTION("DRM driver for Realme GT7 Pro AB849 DSC command mode OLED panel");
MODULE_LICENSE("GPL");
