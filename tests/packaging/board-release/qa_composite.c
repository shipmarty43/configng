// SPDX-License-Identifier: GPL-2.0
/* QEMU-only DRM connector. Uses the same TV reset and mode helpers as H618
 * and reads the real 'video=Composite-1:...' kernel command line. */
#include <linux/module.h>
#include <linux/of.h>
#include <linux/platform_device.h>
#include <drm/drm_atomic_helper.h>
#include <drm/drm_drv.h>
#include <drm/drm_fourcc.h>
#include <drm/drm_gem_framebuffer_helper.h>
#include <drm/drm_gem_shmem_helper.h>
#include <drm/drm_managed.h>
#include <drm/drm_probe_helper.h>
#include <drm/drm_simple_kms_helper.h>

struct fixture {
    struct drm_device drm;
    struct drm_connector connector;
    struct drm_simple_display_pipe pipe;
};

static void tv_reset(struct drm_connector *connector)
{
    drm_atomic_helper_connector_reset(connector);
    if (connector->state)
        drm_atomic_helper_connector_tv_reset(connector);
}
static const struct drm_connector_funcs connector_ops = {
    .reset = tv_reset, .fill_modes = drm_helper_probe_single_connector_modes,
    .destroy = drm_connector_cleanup,
    .atomic_duplicate_state = drm_atomic_helper_connector_duplicate_state,
    .atomic_destroy_state = drm_atomic_helper_connector_destroy_state,
};
static const struct drm_connector_helper_funcs helper = {
    .get_modes = drm_connector_helper_tv_get_modes,
};
static const struct drm_mode_config_funcs config_ops = {
    .fb_create = drm_gem_fb_create, .atomic_check = drm_atomic_helper_check,
    .atomic_commit = drm_atomic_helper_commit,
};
static const struct drm_simple_display_pipe_funcs pipe_ops = {};
static const u32 formats[] = { DRM_FORMAT_XRGB8888 };
DEFINE_DRM_GEM_FOPS(qa_fops);
static const struct drm_driver qa_driver = {
    .driver_features = DRIVER_MODESET | DRIVER_ATOMIC | DRIVER_GEM,
    .name = "qa-composite", .desc = "memory-only composite profile fixture",
    .major = 1, .minor = 0, .fops = &qa_fops, DRM_GEM_SHMEM_DRIVER_OPS,
};

static int probe(struct platform_device *pdev)
{
    struct fixture *f = devm_drm_dev_alloc(&pdev->dev, &qa_driver, struct fixture, drm);
    int ret;
    if (IS_ERR(f)) return PTR_ERR(f);
    ret = drmm_mode_config_init(&f->drm);
    if (ret) return ret;
    f->drm.mode_config.funcs = &config_ops;
    f->drm.mode_config.max_width = 720;
    f->drm.mode_config.max_height = 576;
    ret = drm_connector_init(&f->drm, &f->connector, &connector_ops, DRM_MODE_CONNECTOR_Composite);
    if (ret) return ret;
    f->connector.interlace_allowed = true;
    drm_connector_helper_add(&f->connector, &helper);
    ret = drm_simple_display_pipe_init(&f->drm, &f->pipe, &pipe_ops, formats,
                                      ARRAY_SIZE(formats), NULL, &f->connector);
    if (ret) return ret;
    ret = drm_mode_create_tv_properties(&f->drm, BIT(DRM_MODE_TV_MODE_NTSC) | BIT(DRM_MODE_TV_MODE_PAL));
    if (ret) return ret;
    drm_object_attach_property(&f->connector.base, f->drm.mode_config.tv_mode_property, DRM_MODE_TV_MODE_PAL);
    drm_mode_config_reset(&f->drm);
    platform_set_drvdata(pdev, f);
    return drm_dev_register(&f->drm, 0);
}
static void remove_fixture(struct platform_device *pdev)
{
    struct fixture *f = platform_get_drvdata(pdev);
    drm_dev_unregister(&f->drm);
    drm_atomic_helper_shutdown(&f->drm);
}
static struct platform_device *pdev;
static struct platform_driver driver = {.probe=probe, .remove=remove_fixture, .driver={.name="qa-composite"}};
static int __init fixture_init(void)
{
    if (!of_machine_is_compatible("linux,dummy-virt")) return -ENODEV;
    pdev = platform_create_bundle(&driver, probe, NULL, 0, NULL, 0);
    return PTR_ERR_OR_ZERO(pdev);
}
static void __exit fixture_exit(void)
{
    platform_device_unregister(pdev);
    platform_driver_unregister(&driver);
}
module_init(fixture_init);
module_exit(fixture_exit);
MODULE_LICENSE("GPL");
