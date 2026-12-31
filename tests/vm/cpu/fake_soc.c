// SPDX-License-Identifier: GPL-2.0
/*
 * O pedaço do SM8250 que falta na VM para os drivers reais de cpufreq e de L3:
 * um provedor de interconexão no lugar do caminho até a DDR, e a leitura dos
 * registradores que eles escrevem. Os registradores ficam em uma área da RAM
 * que o run_cpu.py preenche com a tabela de frequências.
 */
#include <linux/interconnect-provider.h>
#include <linux/io.h>
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/slab.h>

#define EPSS_PERF_STATE 0x320

static u8 *regs;
static unsigned int ddr_peak, ddr_votes;
module_param(ddr_peak, uint, 0444);
module_param(ddr_votes, uint, 0444);

/* Páginas: L3, domínio 0, domínio 1, domínio 2. */
static int estado_get(char *buf, const struct kernel_param *kp)
{
	unsigned long page = (unsigned long)kp->arg;

	return sysfs_emit(buf, "%u\n", regs ? *(u32 *)(regs + page * SZ_4K + EPSS_PERF_STATE) : 0);
}

static const struct kernel_param_ops estado_ops = { .get = estado_get };
module_param_cb(l3, &estado_ops, (void *)0, 0444);
module_param_cb(dominio0, &estado_ops, (void *)1, 0444);
module_param_cb(dominio1, &estado_ops, (void *)2, 0444);
module_param_cb(dominio2, &estado_ops, (void *)3, 0444);

static int fake_set(struct icc_node *src, struct icc_node *dst)
{
	WRITE_ONCE(ddr_peak, dst->peak_bw);
	WRITE_ONCE(ddr_votes, ddr_votes + 1);
	trace_printk("ddr %u\n", dst->peak_bw);
	return 0;
}

static int fake_probe(struct platform_device *pdev)
{
	struct resource *res = platform_get_resource(pdev, IORESOURCE_MEM, 0);
	struct icc_onecell_data *data;
	struct icc_provider *icc;
	struct icc_node *node;
	int i, ret;

	icc = devm_kzalloc(&pdev->dev, sizeof(*icc), GFP_KERNEL);
	data = devm_kzalloc(&pdev->dev, struct_size(data, nodes, 2), GFP_KERNEL);
	if (!icc || !data || !res)
		return -ENOMEM;
	regs = devm_memremap(&pdev->dev, res->start, resource_size(res), MEMREMAP_WB);
	if (IS_ERR(regs))
		return PTR_ERR(regs);
	data->num_nodes = 2;
	icc->dev = &pdev->dev;
	icc->set = fake_set;
	icc->aggregate = icc_std_aggregate;
	icc->xlate = of_icc_xlate_onecell;
	icc->data = data;
	icc_provider_init(icc);
	for (i = 0; i < 2; i++) {
		node = icc_node_create_dyn();
		if (IS_ERR(node))
			return PTR_ERR(node);
		ret = icc_node_set_name(node, icc, i ? "ddr" : "cpu");
		if (ret)
			return ret;
		icc_node_add(node, icc);
		data->nodes[i] = node;
	}
	ret = icc_link_nodes(data->nodes[0], &data->nodes[1]);
	return ret ?: icc_provider_register(icc);
}

static const struct of_device_id fake_match[] = { { .compatible = "r8qvm,fake-soc" }, {} };
MODULE_DEVICE_TABLE(of, fake_match);

static struct platform_driver fake_driver = {
	.probe = fake_probe,
	.driver = { .name = "fake_soc", .of_match_table = fake_match, .suppress_bind_attrs = true, .sync_state = icc_sync_state },
};
builtin_platform_driver(fake_driver);

MODULE_DESCRIPTION("DDR e registradores EPSS de mentira para a VM de teste do r8q");
MODULE_LICENSE("GPL");
