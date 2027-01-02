// SPDX-License-Identifier: Apache-2.0
// O mínimo do kernel para compilar governor_adreno_tz.c no host. Todo #include dele cai aqui.
#pragma once
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef uint64_t u64;
typedef int64_t s64;
typedef uint32_t u32;
typedef int64_t ktime_t;

#define PAGE_SIZE 4096
#define USEC_PER_MSEC 1000L
#define GFP_KERNEL 0
#define READ_ONCE(x) (x)
#define max(a, b) ((a) > (b) ? (a) : (b))
#define min_t(t, a, b) ((t)(a) < (t)(b) ? (t)(a) : (t)(b))
#define do_div(n, d) ((n) /= (d))
#define div64_u64(a, b) ((u64)(a) / (u64)(b))
#define wmb() do { } while (0)
#define guard(kind) guard_nothing
#define guard_nothing(lock) do { (void)(lock); } while (0)
#define spin_lock(l) ((void)(l))
#define spin_unlock(l) ((void)(l))
#define DEFINE_MUTEX(n) int n
#define DEFINE_SPINLOCK(n) int n
#define module_param(...)
#define MODULE_PARM_DESC(...)
#define EXPORT_SYMBOL_GPL(...)
#define pr_err(...) (messages++)
#define pr_warn(...) (messages++)
#define pr_debug(...) do { } while (0)

struct device { int unused; };
struct device_attribute { int unused; };
#define DEVICE_ATTR_RO(n) const struct device_attribute dev_attr_##n = { (int)(sizeof(&n##_show) & 0) }

struct devfreq_dev_status {
	unsigned long total_time, busy_time, current_frequency;
	void *private_data;
};
struct devfreq_dev_profile { unsigned long *freq_table; unsigned int max_state, polling_ms; };
struct devfreq {
	struct device dev;
	struct devfreq_dev_profile *profile;
	struct devfreq_dev_status last_status;
	void *data, *governor_data;
};
struct devfreq_msm_adreno_tz_data {
	s64 total_time, busy_time;
	u32 ctxt_aware_target_pwrlevel;
	bool is_64, ctxt_aware_enable;
};
struct devfreq_governor {
	const char *name;
	int (*get_target_freq)(struct devfreq *, unsigned long *);
	int (*event_handler)(struct devfreq *, unsigned int, void *);
	u64 flags;
};
enum { DEVFREQ_GOV_START, DEVFREQ_GOV_STOP, DEVFREQ_GOV_SUSPEND, DEVFREQ_GOV_RESUME, DEVFREQ_GOV_FLAG_IMMUTABLE };
#define DEVFREQ_GOV_ADRENO_TZ "msm-adreno-tz"

static int messages;

// O TrustZone de mentira: o que ele responde e o que recebeu.
static struct { int init, update, reset, offset, calls, level; s64 total, busy; u32 levels[17]; size_t size; bool r8q; } tz;
static struct devfreq_dev_status sample;
static int sample_error;

static inline bool qcom_scm_dcvs_core_available(void) { return true; }
static inline bool qcom_scm_dcvs_ca_available(void) { return true; }
static inline bool of_machine_is_compatible(const char *name) { return tz.r8q && !strcmp(name, "samsung,r8q"); }
static inline int qcom_scm_dcvs_init_v2(const u32 *levels, size_t size, u32 *version)
{
	memcpy(tz.levels, levels, size < sizeof(tz.levels) ? size : sizeof(tz.levels));
	tz.size = size;
	*version = 0;
	return tz.init;
}
static inline int qcom_scm_dcvs_init_ca_v2(const u32 *data, size_t size) { (void)data; (void)size; return 0; }
static inline int qcom_scm_dcvs_reset(void) { return tz.reset; }
static inline int qcom_scm_io_reset(void) { return tz.reset; }
static inline int qcom_scm_dcvs_update_ca_v2(int level, s64 total, s64 busy, int context, int *offset)
{
	(void)context;
	tz.calls++, tz.level = level, tz.total = total, tz.busy = busy;
	*offset = tz.offset;
	return tz.update;
}
static inline int qcom_scm_dcvs_update_v2(int level, s64 total, s64 busy, int *offset) { return qcom_scm_dcvs_update_ca_v2(level, total, busy, 0, offset); }
static inline int qcom_scm_dcvs_update(int level, s64 total, s64 busy, int *offset) { return qcom_scm_dcvs_update_ca_v2(level, total, busy, 0, offset); }

static inline int devfreq_update_stats(struct devfreq *df)
{
	if (!sample_error)
		df->last_status = sample;
	return sample_error;
}
static inline int devfreq_get_freq_level(struct devfreq *df, unsigned long freq)
{
	for (unsigned int i = 0; i < df->profile->max_state; i++)
		if (df->profile->freq_table[i] == freq)
			return i;
	return -EINVAL;
}
static inline int device_create_file(struct device *d, const struct device_attribute *a) { (void)d; (void)a; return 0; }
static inline void device_remove_file(struct device *d, const struct device_attribute *a) { (void)d; (void)a; }
static inline void devfreq_monitor_start(struct devfreq *d) { (void)d; }
static inline void devfreq_monitor_stop(struct devfreq *d) { (void)d; }
static inline void devfreq_monitor_suspend(struct devfreq *d) { (void)d; }
static inline void devfreq_monitor_resume(struct devfreq *d) { (void)d; }
static inline ktime_t ktime_get(void) { return 0; }
static inline s64 ktime_to_ms(ktime_t t) { return t; }
static inline int devm_devfreq_add_governor(struct device *d, struct devfreq_governor *g) { (void)d; (void)g; return 0; }
