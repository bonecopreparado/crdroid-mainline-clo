// SPDX-License-Identifier: GPL-2.0
/*
 * PMIC de mentira num barramento SPMI virtual. Os registradores ficam em uma
 * área da RAM que o run_vm.py preserva entre dois boots e lê como o bootloader
 * leria. Os nós do PMIC vêm do DTB do aparelho.
 */
#include <linux/io.h>
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/spmi.h>

static int fake_read(struct spmi_controller *ctrl, u8 opcode, u8 sid, u16 addr, u8 *buf, size_t len)
{
	u8 *regs = spmi_controller_get_drvdata(ctrl);

	if (sid || addr + len > SZ_64K)
		return -ENODEV;
	memcpy(buf, regs + addr, len);
	return 0;
}

static int fake_write(struct spmi_controller *ctrl, u8 opcode, u8 sid, u16 addr, const u8 *buf, size_t len)
{
	u8 *regs = spmi_controller_get_drvdata(ctrl);

	if (sid || addr + len > SZ_64K)
		return -ENODEV;
	memcpy(regs + addr, buf, len);
	return 0;
}

static int fake_probe(struct platform_device *pdev)
{
	struct spmi_controller *ctrl = devm_spmi_controller_alloc(&pdev->dev, 0);
	struct resource *res = platform_get_resource(pdev, IORESOURCE_MEM, 0);
	u8 *regs;

	if (IS_ERR(ctrl))
		return PTR_ERR(ctrl);
	if (!res || resource_size(res) != SZ_64K)
		return -EINVAL;
	regs = devm_memremap(&pdev->dev, res->start, SZ_64K, MEMREMAP_WB);
	if (IS_ERR(regs))
		return PTR_ERR(regs);
	spmi_controller_set_drvdata(ctrl, regs);
	ctrl->read_cmd = fake_read;
	ctrl->write_cmd = fake_write;
	return devm_spmi_controller_add(&pdev->dev, ctrl);
}

static const struct of_device_id fake_match[] = { { .compatible = "r8qvm,fake-spmi" }, {} };
MODULE_DEVICE_TABLE(of, fake_match);

static struct platform_driver fake_driver = {
	.probe = fake_probe,
	.driver = { .name = "fake_pmic", .of_match_table = fake_match, .suppress_bind_attrs = true },
};
builtin_platform_driver(fake_driver);

MODULE_DESCRIPTION("PMIC de mentira para a VM de teste do r8q");
MODULE_LICENSE("GPL");
