// SPDX-License-Identifier: GPL-2.0
/* Módulo inerte. Só existe para o carregador aceitar ou recusar. */
#include <linux/module.h>
#include <linux/slab.h>

static void *block;

static int __init probe_init(void)
{
	block = kmalloc(64, GFP_KERNEL);
	return block ? 0 : -ENOMEM;
}

static void __exit probe_exit(void)
{
	kfree(block);
}

module_init(probe_init);
module_exit(probe_exit);
MODULE_DESCRIPTION("Teste do carregador de módulos");
MODULE_LICENSE("GPL");
