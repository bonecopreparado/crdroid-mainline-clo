// SPDX-License-Identifier: GPL-2.0
/*
 * MAX77705 e bateria de mentira para testar o driver do carregador na VM.
 *
 * O chip é um vetor de registradores num barramento I2C virtual, que o init.c
 * também lê e escreve por /dev/i2c-9. A bateria só informa a temperatura.
 */
#include <linux/i2c.h>
#include <linux/irq.h>
#include <linux/irqdesc.h>
#include <linux/module.h>
#include <linux/power_supply.h>
#include <linux/property.h>

#define REG_INT 0xb0

static int temp = 250;
module_param(temp, int, 0644);
MODULE_PARM_DESC(temp, "temperatura em décimos de grau; INT_MIN simula sensor com falha");

static bool limits = true;
module_param(limits, bool, 0444);
MODULE_PARM_DESC(limits, "descreve a bateria com os limites do DTS do r8q");

static u8 regs[256];
static int irq;

static int irq_set(const char *val, const struct kernel_param *kp)
{
	unsigned int bit;
	int rc = kstrtouint(val, 0, &bit);

	if (rc || bit > 7 || !irq)
		return rc ?: -EINVAL;
	regs[REG_INT] |= BIT(bit);
	generic_handle_irq_safe(irq);
	return 0;
}

static const struct kernel_param_ops irq_ops = { .set = irq_set };
module_param_cb(irq, &irq_ops, NULL, 0200);
MODULE_PARM_DESC(irq, "bit do registrador INT que gera a interrupção");

static s32 fake_xfer(struct i2c_adapter *adap, u16 addr, unsigned short flags,
		     char rw, u8 reg, int size, union i2c_smbus_data *data)
{
	if (addr != 0x69)
		return -ENXIO;
	if (size == I2C_SMBUS_QUICK)
		return 0;
	if (size != I2C_SMBUS_BYTE_DATA)
		return -EOPNOTSUPP;
	if (rw == I2C_SMBUS_WRITE) {
		regs[reg] = data->byte;
	} else {
		data->byte = regs[reg];
		if (reg == REG_INT)
			regs[reg] = 0;
	}
	return 0;
}

static u32 fake_func(struct i2c_adapter *adap)
{
	return I2C_FUNC_SMBUS_QUICK | I2C_FUNC_SMBUS_BYTE_DATA;
}

static const struct i2c_algorithm fake_algo = {
	.smbus_xfer = fake_xfer,
	.functionality = fake_func,
};

static struct i2c_adapter adapter = {
	.owner = THIS_MODULE,
	.name = "r8q-fake",
	.algo = &fake_algo,
	.nr = 9,
};

static int gauge_get(struct power_supply *psy, enum power_supply_property psp,
		     union power_supply_propval *val)
{
	val->intval = READ_ONCE(temp);
	return val->intval == INT_MIN ? -ENODATA : 0;
}

static const enum power_supply_property gauge_props[] = { POWER_SUPPLY_PROP_TEMP };
static const struct power_supply_desc gauge_desc = {
	.name = "max170xx_battery",
	.type = POWER_SUPPLY_TYPE_BATTERY,
	.properties = gauge_props,
	.num_properties = ARRAY_SIZE(gauge_props),
	.get_property = gauge_get,
};

/* Os mesmos valores do nó battery de sm8250-samsung-r8q.dts. */
static const u32 range[] = { 0, 50 }, alert[] = { 15, 42 };
static struct property_entry battery_props[] = {
	PROPERTY_ENTRY_STRING("compatible", "simple-battery"),
	PROPERTY_ENTRY_U32("charge-full-design-microamp-hours", 4500000),
	PROPERTY_ENTRY_U32("voltage-max-design-microvolt", 4350000),
	PROPERTY_ENTRY_U32("constant-charge-current-max-microamp", 3000000),
	PROPERTY_ENTRY_U32_ARRAY("operating-range-celsius", range),
	PROPERTY_ENTRY_U32_ARRAY("alert-celsius", alert),
	{ }
};
static const struct software_node battery = { .name = "r8q-fake-battery", .properties = battery_props };
static const struct property_entry charger_props[] = {
	PROPERTY_ENTRY_REF("monitored-battery", &battery),
	{ }
};
static const struct software_node charger = { .name = "r8q-fake-charger", .properties = charger_props };
static const struct software_node *nodes[] = { &battery, &charger, NULL };

static struct power_supply *gauge;

static int __init fake_init(void)
{
	struct i2c_board_info info = { I2C_BOARD_INFO("max77705-charger", 0x69), .swnode = &charger };
	struct i2c_client *client;
	int rc;

	if (!limits)
		battery_props[4] = (struct property_entry){ };
	rc = software_node_register_node_group(nodes);
	if (rc)
		return rc;
	/* No DTS a bateria não é um dispositivo; sem isto o driver espera por ele. */
	fwnode_dev_initialized(software_node_fwnode(&battery), true);
	gauge = power_supply_register(NULL, &gauge_desc, NULL);
	rc = PTR_ERR_OR_ZERO(gauge);
	if (rc)
		goto nodes;
	irq = irq_alloc_desc(NUMA_NO_NODE);
	rc = irq;
	if (irq < 0)
		goto gauge;
	irq_set_chip_and_handler(irq, &dummy_irq_chip, handle_simple_irq);
	regs[0xb2] = BIT(6);	/* INT_OK: só o cabo tem energia */
	regs[0xb4] = 1;		/* DETAILS_01: carga em corrente constante */
	rc = i2c_add_numbered_adapter(&adapter);
	if (rc)
		goto irq;
	info.irq = irq;
	client = i2c_new_client_device(&adapter, &info);
	rc = PTR_ERR_OR_ZERO(client);
	if (!rc)
		return 0;
	i2c_del_adapter(&adapter);
irq:
	irq_free_desc(irq);
gauge:
	power_supply_unregister(gauge);
nodes:
	software_node_unregister_node_group(nodes);
	return rc;
}

static void __exit fake_exit(void)
{
	i2c_del_adapter(&adapter);
	irq_free_desc(irq);
	power_supply_unregister(gauge);
	software_node_unregister_node_group(nodes);
}

module_init(fake_init);
module_exit(fake_exit);
MODULE_DESCRIPTION("MAX77705 e bateria virtuais para teste");
MODULE_LICENSE("GPL");
