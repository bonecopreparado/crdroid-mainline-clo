// SPDX-License-Identifier: Apache-2.0
/*
 * PID 1 da VM de teste. Exercita, em um kernel compilado para o r8q, o que o
 * Android usa até o primeiro boot. Cada linha de resultado tem a forma
 *     TEST <nome> PASS|FAIL|SKIP <detalhe>
 * No fim desliga a VM. Não serve para rodar no aparelho.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/android/binder.h>
#include <linux/android/binderfs.h>
#include <linux/bpf.h>
#include <linux/capability.h>
#include <linux/dma-heap.h>
#include <linux/i2c.h>
#include <linux/i2c-dev.h>
#include <linux/if_tun.h>
#include <linux/neighbour.h>
#include <linux/reboot.h>
#include <linux/rtnetlink.h>
#include <linux/userfaultfd.h>
#include <net/if.h>
#include <poll.h>
#include <sched.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/prctl.h>
#include <sys/reboot.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/swap.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <sys/xattr.h>
#include <unistd.h>
#include <dirent.h>

static void result(const char *name, const char *state, const char *fmt, ...)
{
	va_list ap;

	printf("TEST %s %s ", name, state);
	va_start(ap, fmt);
	vprintf(fmt, ap);
	va_end(ap);
	printf("\n");
	fflush(stdout);
}
#define CHECK(name, ok, ...) result(name, (ok) ? "PASS" : "FAIL", __VA_ARGS__)

static int put(const char *path, const char *text)
{
	int fd = open(path, O_WRONLY | O_CLOEXEC), rc = 0;

	if (fd < 0)
		return -errno;
	if (write(fd, text, strlen(text)) < 0)
		rc = -errno;
	close(fd);
	return rc;
}

static const char *get(const char *path)
{
	static char buf[4096];
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	ssize_t n;

	buf[0] = 0;
	if (fd < 0)
		return buf;
	n = read(fd, buf, sizeof(buf) - 1);
	close(fd);
	buf[n > 0 ? n : 0] = 0;
	if (n > 0 && buf[n - 1] == '\n')
		buf[n - 1] = 0;
	return buf;
}

/* ---------------------------------------------------------------- SELinux */

static int load_policy(void)
{
	int fd, rc = -1;
	struct stat st;
	void *p;

	if (mount("selinuxfs", "/sys/fs/selinux", "selinuxfs", 0, NULL)) {
		result("selinux-policy", "FAIL", "mount selinuxfs errno=%d", errno);
		return -1;
	}
	fd = open("/policy", O_RDONLY);
	if (fd < 0 || fstat(fd, &st)) {
		result("selinux-policy", "SKIP", "sem /policy");
		return -1;
	}
	p = mmap(NULL, st.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
	close(fd);
	fd = open("/sys/fs/selinux/load", O_WRONLY);
	if (fd >= 0) {
		rc = write(fd, p, st.st_size) == st.st_size ? 0 : -errno;
		close(fd);
	}
	CHECK("selinux-policy", rc == 0, "rc=%d policyvers=%s", rc,
	      get("/sys/fs/selinux/policyvers"));
	return rc;
}

static void check_label(const char *name, const char *path, const char *type)
{
	char want[128], have[256] = "";

	snprintf(want, sizeof(want), "u:object_r:%s:s0", type);
	if (lgetxattr(path, "security.selinux", have, sizeof(have) - 1) < 0)
		snprintf(have, sizeof(have), "errno=%d", errno);
	CHECK(name, !strcmp(want, have), "%s tem %s, esperado %s", path, have, want);
}

/* -------------------------------------------------------------------- BPF */

static long bpf(int cmd, union bpf_attr *attr)
{
	return syscall(__NR_bpf, cmd, attr, sizeof(*attr));
}

static int make_map(void)
{
	union bpf_attr a = {
		.map_type = BPF_MAP_TYPE_ARRAY, .key_size = 4, .value_size = 4, .max_entries = 1,
	};

	return bpf(BPF_MAP_CREATE, &a);
}

static int make_prog(void)
{
	static char log[4096];
	struct bpf_insn insns[] = {
		{ .code = BPF_ALU64 | BPF_MOV | BPF_K, .dst_reg = BPF_REG_0, .imm = 0 },
		{ .code = BPF_JMP | BPF_EXIT },
	};
	union bpf_attr a = {
		.prog_type = BPF_PROG_TYPE_SCHED_CLS,
		.insns = (uintptr_t)insns, .insn_cnt = 2, .license = (uintptr_t)"GPL",
		.log_buf = (uintptr_t)log, .log_size = sizeof(log), .log_level = 1,
	};

	return bpf(BPF_PROG_LOAD, &a);
}

static int pin(int fd, const char *path)
{
	union bpf_attr a = { .bpf_fd = fd, .pathname = (uintptr_t)path };

	return bpf(BPF_OBJ_PIN, &a) ? -errno : 0;
}

/* O NetBpfLoad encerra o boot se qualquer uma destas condições falhar. */
static void test_netbpfload(void)
{
	union bpf_attr a = {};
	int prog, map, eprog, emap;

	prog = bpf(BPF_PROG_GET_NEXT_ID, &a);
	eprog = errno;
	memset(&a, 0, sizeof(a));
	map = bpf(BPF_MAP_GET_NEXT_ID, &a);
	emap = errno;
	CHECK("bpf-nenhum-objeto-antes", prog && map && eprog == ENOENT && emap == ENOENT,
	      "prog=%d/%d map=%d/%d", prog, eprog, map, emap);

	prog = put("/proc/sys/kernel/unprivileged_bpf_disabled", "0\n");
	map = put("/proc/sys/net/core/bpf_jit_enable", "1\n");
	eprog = put("/proc/sys/net/core/bpf_jit_kallsyms", "1\n");
	CHECK("bpf-sysctls", !prog && !map && !eprog, "unpriv=%d jit=%d kallsyms=%d",
	      prog, map, eprog);
}

static void test_bpf_labels(int have_policy)
{
	static const struct { const char *dir, *type; } dirs[] = {
		{ "tethering", "fs_bpf_tethering" }, { "netd_shared", "fs_bpf_netd_shared" },
		{ "netd_readonly", "fs_bpf_netd_readonly" }, { "net_shared", "fs_bpf_net_shared" },
		{ "net_private", "fs_bpf_net_private" }, { "loader", "fs_bpf_loader" },
	};
	const char *tmp = "/sys/fs/bpf/net_shared/tmp", *map = "/sys/fs/bpf/net_shared/map_clatd";
	const char *prog = "/sys/fs/bpf/net_shared/prog_clatd";
	char path[128], name[64];
	int fd, rc;

	umask(0);
	for (size_t i = 0; i < sizeof(dirs) / sizeof(dirs[0]); i++) {
		snprintf(path, sizeof(path), "/sys/fs/bpf/%s", dirs[i].dir);
		if (mkdir(path, 01777)) {
			result("bpf-mkdir", "FAIL", "%s errno=%d", path, errno);
			continue;
		}
		snprintf(name, sizeof(name), "bpf-rotulo-%s", dirs[i].dir);
		if (have_policy)
			check_label(name, path, dirs[i].type);
	}
	if (have_policy)
		check_label("bpf-rotulo-raiz", "/sys/fs/bpf", "fs_bpf");

	fd = make_map();
	rc = fd < 0 ? -errno : pin(fd, tmp);
	if (!rc && renameat2(AT_FDCWD, tmp, AT_FDCWD, map, RENAME_NOREPLACE))
		rc = -errno;
	CHECK("bpf-mapa-fixado", rc == 0, "rc=%d", rc);
	if (have_policy && !rc)
		check_label("bpf-rotulo-mapa", map, "fs_bpf_net_shared");

	fd = make_prog();
	rc = fd < 0 ? -errno : pin(fd, prog);
	CHECK("bpf-programa-fixado", rc == 0, "rc=%d", rc);
	if (have_policy && !rc)
		check_label("bpf-rotulo-programa", prog, "fs_bpf_net_shared");
}

/* ----------------------------------------------------------------- Binder */

#define BINDER_MAP (1 << 20)

static int binder_io(int fd, void *w, size_t wn, void *r, size_t rn, size_t *got)
{
	struct binder_write_read b = {
		.write_buffer = (uintptr_t)w, .write_size = wn,
		.read_buffer = (uintptr_t)r, .read_size = rn,
	};
	int rc;

	do
		rc = ioctl(fd, BINDER_WRITE_READ, &b);
	while (rc < 0 && errno == EINTR);
	if (got)
		*got = b.read_consumed;
	return rc < 0 ? -errno : 0;
}

static struct binder_transaction_data *find_txn(uint8_t *buf, size_t n, uint32_t want)
{
	size_t at = 0;

	while (at + 4 <= n) {
		uint32_t cmd;

		memcpy(&cmd, buf + at, 4);
		at += 4;
		if (cmd == want)
			return (void *)(buf + at);
		if (cmd == BR_TRANSACTION_SEC_CTX && want == BR_TRANSACTION)
			return (void *)(buf + at);
		at += _IOC_SIZE(cmd);
	}
	return NULL;
}

static int binder_open(const char *dev, void **map)
{
	int fd = open(dev, O_RDWR | O_CLOEXEC);

	if (fd < 0)
		return -errno;
	*map = mmap(NULL, BINDER_MAP, PROT_READ, MAP_PRIVATE | MAP_NORESERVE, fd, 0);
	return *map == MAP_FAILED ? -errno : fd;
}

static void binder_server(const char *dev, int ready)
{
	struct flat_binder_object obj = { .flags = 0 };
	uint32_t enter = BC_ENTER_LOOPER;
	uint8_t buf[512];
	size_t n;
	void *map;
	int fd = binder_open(dev, &map), rc;

	rc = fd < 0 ? fd : ioctl(fd, BINDER_SET_CONTEXT_MGR_EXT, &obj) ? -errno : 0;
	if (write(ready, &rc, sizeof(rc)) != sizeof(rc) || rc)
		_exit(1);
	binder_io(fd, &enter, sizeof(enter), NULL, 0, NULL);
	for (;;) {
		struct binder_transaction_data *t;
		struct __attribute__((packed)) {
			uint32_t free_cmd; binder_uintptr_t buffer;
			uint32_t reply_cmd; struct binder_transaction_data reply;
		} out = { .free_cmd = BC_FREE_BUFFER, .reply_cmd = BC_REPLY };
		static uint32_t answer;

		if (binder_io(fd, NULL, 0, buf, sizeof(buf), &n))
			_exit(2);
		t = find_txn(buf, n, BR_TRANSACTION);
		if (!t)
			continue;
		memcpy(&answer, (void *)(uintptr_t)t->data.ptr.buffer, 4);
		answer ^= 0xffffffff;
		out.buffer = t->data.ptr.buffer;
		out.reply.data_size = 4;
		out.reply.data.ptr.buffer = (uintptr_t)&answer;
		if (binder_io(fd, &out, sizeof(out), NULL, 0, NULL))
			_exit(3);
	}
}

static void test_binder(const char *dev)
{
	struct binder_version v = {};
	struct __attribute__((packed)) {
		uint32_t cmd; struct binder_transaction_data t;
	} out = { .cmd = BC_TRANSACTION };
	uint32_t ask = 0x00c0ffee, answer = 0;
	struct binder_transaction_data *t = NULL;
	uint8_t buf[512];
	int fd, p[2], rc = -1, tries = 10;
	char name[64];
	size_t n;
	pid_t pid;
	void *map;

	snprintf(name, sizeof(name), "binder-%s", strrchr(dev, '/') + 1);
	if (pipe(p))
		return;
	pid = fork();
	if (!pid)
		binder_server(dev, p[1]);
	close(p[1]);
	if (read(p[0], &rc, sizeof(rc)) != sizeof(rc) || rc) {
		result(name, "FAIL", "context manager rc=%d", rc);
		goto out;
	}
	fd = binder_open(dev, &map);
	if (fd < 0) {
		result(name, "FAIL", "open rc=%d", fd);
		goto out;
	}
	ioctl(fd, BINDER_VERSION, &v);
	out.t.code = 1;
	out.t.data_size = 4;
	out.t.data.ptr.buffer = (uintptr_t)&ask;
	rc = binder_io(fd, &out, sizeof(out), buf, sizeof(buf), &n);
	while (!rc && !(t = find_txn(buf, n, BR_REPLY)) && tries--)
		rc = binder_io(fd, NULL, 0, buf, sizeof(buf), &n);
	if (t)
		memcpy(&answer, (void *)(uintptr_t)t->data.ptr.buffer, 4);
	CHECK(name, answer == ~ask, "protocolo=%d rc=%d resposta=%#x", v.protocol_version, rc, answer);
	close(fd);
out:
	kill(pid, SIGKILL);
	waitpid(pid, NULL, 0);
	close(p[0]);
}

/* ---------------------------------------------------------------- módulos */

static void test_modules(void)
{
	DIR *d = opendir("/mod");
	struct dirent *e;

	while (d && (e = readdir(d))) {
		char path[300], name[300];
		int fd, rc;

		if (!strstr(e->d_name, ".ko"))
			continue;
		snprintf(path, sizeof(path), "/mod/%s", e->d_name);
		snprintf(name, sizeof(name), "modulo-%.*s", (int)(strlen(e->d_name) - 3), e->d_name);
		fd = open(path, O_RDONLY | O_CLOEXEC);
		rc = syscall(__NR_finit_module, fd, "", 0) ? -errno : 0;
		close(fd);
		/* O script do host sabe qual resultado é o correto para cada arquivo. */
		result(name, rc ? "RECUSADO" : "CARREGADO", "rc=%d", rc);
		if (!rc)
			syscall(__NR_delete_module, "probe", O_NONBLOCK);
	}
	if (d)
		closedir(d);
}

/* --------------------------------------------- falta de memória provocada */

/*
 * Repete uma operação fazendo falhar a 1ª alocação de memória, depois a 2ª, até
 * não sobrar nenhuma. Só o kernel de depuração (debug.config) provoca a falha, e
 * nele o KASAN acusa o caminho de erro que libera duas vezes ou usa memória já
 * liberada. undo desfaz o que op conseguiu fazer.
 */
static void test_no_memory(const char *name, int (*op)(void), int (*undo)(void))
{
	int fd = open("/proc/thread-self/fail-nth", O_RDWR | O_CLOEXEC);
	int denied = 0, errors = 0, rc = 0;
	unsigned int left = 0;
	char text[16];

	if (fd < 0) {
		result(name, "SKIP", "kernel sem falha provocada");
		return;
	}
	mount("debugfs", "/sys/kernel/debug", "debugfs", 0, NULL);
	put("/sys/kernel/debug/failslab/ignore-gfp-wait", "N");
	put("/sys/kernel/debug/failslab/verbose", "0");
	/* O arquivo guarda quantas alocações faltam para a falha. Zero: já falhou. */
	while (!left && denied < 3000) {
		int n = snprintf(text, sizeof(text), "%d", denied + 1);

		if (pwrite(fd, text, n, 0) != n)
			break;
		rc = op();
		n = pread(fd, text, sizeof(text) - 1, 0);
		if (n <= 0 || pwrite(fd, "0", 1, 0) != 1)
			break;
		text[n] = 0;
		left = atoi(text);
		denied += !left;
		errors += rc != 0;
		if (!rc)
			undo();
	}
	close(fd);
	CHECK(name, errors && left && !rc, "%d alocações negadas, %d erros devolvidos, sem falha: rc=%d",
	      denied, errors, rc);
}

/*
 * Memória alocada que nada mais aponta. O kmemleak só acusa um objeto com mais
 * de 5 s e que não mudou desde a busca anterior, por isso são duas.
 */
static void test_leaks(void)
{
	const char *path = "/sys/kernel/debug/kmemleak";
	int found = 0, rc;
	char line[512];
	FILE *f;

	mount("debugfs", "/sys/kernel/debug", "debugfs", 0, NULL);
	if (access(path, F_OK)) {
		result("sem-vazamento", "SKIP", "kernel sem kmemleak");
		return;
	}
	rc = put(path, "scan");
	sleep(6);
	rc = rc ? rc : put(path, "scan");
	f = fopen(path, "r");
	while (f && fgets(line, sizeof(line), f)) {
		found += !strncmp(line, "unreferenced object", 19);
		if (found <= 5)
			printf("LEAK %s", line);
	}
	CHECK("sem-vazamento", !rc && f && !found, "busca=%d, %d objetos sem dono", rc, found);
	if (f)
		fclose(f);
}

/* ------------------------------------------------- temperatura da bateria */

/*
 * O driver real do carregador contra um chip de mentira. Os limites do DTS são
 * 0 a 50 graus para carregar e 15 a 42 para carregar com corrente cheia, com
 * 2 graus de folga para voltar.
 */
#define FAKE "/sys/module/fake_charger/parameters"
#define CHG "/sys/bus/i2c/devices/9-0069"
#define CHG_DRIVER "/sys/bus/i2c/drivers/max77705-charger/"
#define NO_TEMP "-2147483648"
enum { INT_OK = 0xb2, DETAILS_01 = 0xb4, MODE = 0xb7, CURRENT = 0xb9, FLOAT = 0xbb };
enum { WIRELESS = 5, CABLE = 6 };

struct chg_state {
	int mode, ma, mv;
};

static const struct chg_state full = { 5, 3000, 4350 }, cold = { 5, 350, 4350 },
	warm = { 5, 1500, 4150 }, stopped = { 4 };
static int chg_fd;

static int chg_reg(int reg, int value)
{
	union i2c_smbus_data data = { .byte = value };
	struct i2c_smbus_ioctl_data io = {
		.read_write = value < 0 ? I2C_SMBUS_READ : I2C_SMBUS_WRITE,
		.command = reg, .size = I2C_SMBUS_BYTE_DATA, .data = &data,
	};

	return ioctl(chg_fd, I2C_SMBUS, &io) ? -errno : data.byte;
}

static struct chg_state chg_now(void)
{
	int cv = chg_reg(FLOAT, -1) & 0x3f;

	return (struct chg_state){ chg_reg(MODE, -1) & 0xf, (chg_reg(CURRENT, -1) & 0x3f) * 50,
				   cv <= 4 ? 4000 + cv * 50 : 4160 + cv * 10 };
}

/* Com a carga parada, corrente e tensão programadas não importam. */
static int chg_is(struct chg_state now, struct chg_state want)
{
	return now.mode == want.mode && (want.mode == 4 || (now.ma == want.ma && now.mv == want.mv));
}

/* Muda a temperatura e espera. O driver mede sozinho a cada 10 s; irq antecipa. */
static void chg_expect(const char *name, const char *temp, int irq, struct chg_state want)
{
	struct chg_state now;
	int tries = irq < 0 ? 130 : 5;

	put(FAKE "/temp", temp);
	if (irq >= 0) {
		put(FAKE "/irq", irq == CABLE ? "6" : "5");
		usleep(300000);
	}
	while (!chg_is(now = chg_now(), want) && tries--)
		usleep(100000);
	CHECK(name, chg_is(now, want), "%s/10 graus: modo=%#x %d mA %d mV, esperado modo=%#x %d mA %d mV",
	      temp, now.mode, now.ma, now.mv, want.mode, want.ma, want.mv);
}

static int insmod(const char *path, const char *params)
{
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	int rc = syscall(__NR_finit_module, fd, params, 0) ? -errno : 0;

	close(fd);
	return rc;
}

static int chg_start(const char *params)
{
	int rc = insmod("/chg/fake_charger.ko", params);

	if (!rc)
		rc = insmod("/chg/max77705_charger.ko", "");
	chg_fd = open("/dev/i2c-9", O_RDWR | O_CLOEXEC);
	if (!rc && ioctl(chg_fd, I2C_SLAVE_FORCE, 0x69))
		rc = -errno;
	return rc;
}

static void chg_stop(void)
{
	close(chg_fd);
	syscall(__NR_delete_module, "max77705_charger", O_NONBLOCK);
	syscall(__NR_delete_module, "fake_charger", O_NONBLOCK);
}

static int chg_awake(void)
{
	char path[320];
	DIR *d = opendir(CHG "/wakeup");
	struct dirent *e;
	int active = -1;

	while (d && (e = readdir(d)))
		if (!strncmp(e->d_name, "wakeup", 6)) {
			snprintf(path, sizeof(path), CHG "/wakeup/%s/active_time_ms", e->d_name);
			active = atoi(get(path)) > 0;
		}
	if (d)
		closedir(d);
	return active;
}

static int chg_bind(void)
{
	return put(CHG_DRIVER "bind", "9-0069");
}

static int chg_unbind(void)
{
	return put(CHG_DRIVER "unbind", "9-0069");
}

static void test_charger(void)
{
	const char *current = "/sys/class/power_supply/max77705-charger/constant_charge_current";
	int rc, awake, asleep;

	if (access("/chg/max77705_charger.ko", R_OK)) {
		result("carga", "SKIP", "kernel sem o módulo do carregador");
		return;
	}
	rc = chg_start("");
	if (rc) {
		result("carga", "FAIL", "rc=%d", rc);
		return;
	}
	chg_expect("carga-normal", "250", CABLE, full);
	awake = chg_awake();

	chg_expect("carga-quente-sem-irq", "430", -1, warm);
	put(current, "3000000");
	chg_expect("carga-quente-pedido-3A", "430", CABLE, warm);
	chg_expect("carga-parada-50", "500", CABLE, stopped);
	chg_expect("carga-parada-folga", "480", CABLE, stopped);
	put(CHG "/bypass_charging", "0");
	chg_expect("carga-parada-bypass", "550", CABLE, stopped);
	chg_expect("carga-parada-sem-sensor", NO_TEMP, CABLE, stopped);
	chg_reg(INT_OK, 0);
	chg_expect("carga-parada-cabo-solto", "550", CABLE, stopped);
	chg_reg(INT_OK, 1 << CABLE);
	chg_expect("carga-volta-devagar", "479", CABLE, warm);
	chg_expect("carga-quente-folga", "400", CABLE, warm);
	chg_expect("carga-volta-normal", "399", CABLE, full);

	chg_expect("carga-fria", "149", CABLE, cold);
	chg_expect("carga-parada-0", "-1", CABLE, stopped);
	chg_expect("carga-parada-0-folga", "19", CABLE, stopped);
	chg_expect("carga-volta-fria", "20", CABLE, cold);
	chg_expect("carga-fria-folga", "169", CABLE, cold);
	chg_expect("carga-fria-normal", "170", CABLE, full);
	chg_expect("carga-sem-sensor", NO_TEMP, CABLE, cold);

	chg_reg(INT_OK, 1 << WIRELESS);
	chg_expect("carga-sem-fio-45", "450", WIRELESS, stopped);
	chg_expect("carga-sem-fio-43", "429", WIRELESS, warm);
	chg_reg(INT_OK, 1 << CABLE);

	put(CHG "/bypass_charging", "1");
	chg_expect("carga-bypass", "250", CABLE, stopped);
	put(CHG "/bypass_charging", "0");
	put(current, "1000000");
	chg_expect("carga-pedido-1A", "250", CABLE, (struct chg_state){ 5, 1000, 4350 });

	chg_reg(DETAILS_01, 4);
	put(FAKE "/irq", "6");
	usleep(300000);
	asleep = chg_awake();
	CHECK("carga-suspensao", awake == 1 && asleep == 0,
	      "acordado carregando=%d com a bateria cheia=%d", awake, asleep);
	chg_stop();

	/* Uma bateria sem limites no DTS continua como antes. */
	rc = chg_start("limits=0");
	if (rc)
		result("carga-sem-limites", "FAIL", "rc=%d", rc);
	else
		chg_expect("carga-sem-limites", "550", CABLE, full);
	chg_stop();

	if (!chg_start("") && !chg_unbind())
		test_no_memory("carga-sem-memoria", chg_bind, chg_unbind);
	chg_stop();
}

/* -------------------------------------------------- memória compartilhada */

#define ASHMEM_GET_SIZE		_IO(0x77, 4)
#define ASHMEM_SET_PROT_MASK	_IOW(0x77, 5, unsigned long)
#define ASHMEM_GET_PROT_MASK	_IO(0x77, 6)

static void test_shared_memory(void)
{
	int fd = memfd_create("teste", MFD_CLOEXEC | MFD_ALLOW_SEALING);
	long size, set, prot;
	void *p;

	if (ftruncate(fd, 8192))
		return;
	size = ioctl(fd, ASHMEM_GET_SIZE, NULL);
	set = ioctl(fd, ASHMEM_SET_PROT_MASK, PROT_READ);
	prot = ioctl(fd, ASHMEM_GET_PROT_MASK, NULL);
	p = mmap(NULL, 8192, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
	CHECK("ashmem-sobre-memfd", size == 8192 && !set && !(prot & PROT_WRITE) && p == MAP_FAILED,
	      "tamanho=%ld set=%ld prot=%#lx mmap_escrita=%s", size, set, prot,
	      p == MAP_FAILED ? "negado" : "aceito");
	close(fd);

	fd = syscall(__NR_userfaultfd, O_CLOEXEC | UFFD_USER_MODE_ONLY);
	if (fd >= 0) {
		struct uffdio_api api = {
			.api = UFFD_API,
			.features = UFFD_FEATURE_MISSING_SHMEM | UFFD_FEATURE_MINOR_SHMEM,
		};
		int rc = ioctl(fd, UFFDIO_API, &api) ? -errno : 0;

		CHECK("userfaultfd-shmem", rc == 0, "rc=%d", rc);
		close(fd);
	} else {
		result("userfaultfd-shmem", "FAIL", "errno=%d", errno);
	}

	fd = open("/dev/dma_heap/system", O_RDONLY | O_CLOEXEC);
	if (fd >= 0) {
		struct dma_heap_allocation_data a = { .len = 65536, .fd_flags = O_RDWR | O_CLOEXEC };
		int rc = ioctl(fd, DMA_HEAP_IOCTL_ALLOC, &a) ? -errno : 0;

		p = rc ? MAP_FAILED : mmap(NULL, a.len, PROT_READ | PROT_WRITE, MAP_SHARED, a.fd, 0);
		if (p != MAP_FAILED)
			memset(p, 0x5a, a.len);
		CHECK("dma-heap-system", p != MAP_FAILED, "rc=%d", rc);
		close(fd);
	} else {
		result("dma-heap-system", "FAIL", "errno=%d", errno);
	}
}

/* ------------------------------------------ quem pode mover tarefas no cgroup */

/* Devolve 0 ou o errno de quando "mover" tenta pôr um processo de "target" em outro grupo. */
static int can_move(uid_t mover, int nice_cap, uid_t target, const char *file)
{
	struct __user_cap_header_struct head = { _LINUX_CAPABILITY_VERSION_3, 0 };
	struct __user_cap_data_struct caps[2] = { { 0 } };
	pid_t victim, pid;
	int status = 0, ready[2];
	char text[16];

	if (pipe(ready))
		return errno;
	victim = fork();
	if (!victim) {
		if (setresuid(target, target, target) || write(ready[1], "x", 1) != 1)
			_exit(1);
		for (;;)
			pause();
	}
	close(ready[1]);
	if (read(ready[0], text, 1) != 1)
		status = 0xff00;
	close(ready[0]);
	snprintf(text, sizeof(text), "%d", victim);
	pid = status ? -1 : fork();
	if (!pid) {
		caps[0].effective = caps[0].permitted = nice_cap ? 1 << CAP_SYS_NICE : 0;
		if (prctl(PR_SET_KEEPCAPS, 1, 0, 0, 0) || setresuid(mover, mover, mover) || syscall(SYS_capset, &head, caps))
			_exit(255);
		_exit(-put(file, text));
	}
	if (pid > 0)
		waitpid(pid, &status, 0);
	kill(victim, SIGKILL);
	waitpid(victim, NULL, 0);
	return WIFEXITED(status) ? WEXITSTATUS(status) : 255;
}

/*
 * O system_server (1000) e o lmkd (1069) mudam o perfil dos aplicativos sem ser root. O fork
 * abre essa porta no cgroup v1. Ela tem que continuar fechada para todo o resto.
 */
static void test_profiles(void)
{
	static const char procs[] = "/dev/cpuctl/top-app/cgroup.procs", tasks[] = "/dev/cpuctl/top-app/tasks";
	static const struct { uid_t mover; int cap; uid_t target; const char *file; int want; const char *what; } t[] = {
		{ 1000, 1, 10123, procs, 0, "system move aplicativo" },
		{ 1069, 1, 1000, procs, 0, "lmkd move o system_server" },
		{ 1000, 1, 1027, procs, 0, "system move o NFC" },
		{ 1000, 1, 0, procs, EACCES, "system move root" },
		{ 1000, 0, 10123, procs, EACCES, "system sem CAP_SYS_NICE" },
		{ 1000, 1, 10123, tasks, EACCES, "system move uma thread só" },
		{ 1000, 1, 1041, procs, EACCES, "system move o áudio" },
		{ 10123, 1, 10124, procs, EACCES, "aplicativo move aplicativo" },
		{ 10123, 0, 0, procs, EACCES, "aplicativo move root" },
	};
	char bad[256] = "";
	size_t n = sizeof(t) / sizeof(t[0]);

	/* Sem isto a permissão do arquivo barraria antes da regra. */
	chmod(procs, 0666);
	chmod(tasks, 0666);
	for (size_t i = 0; i < n; i++) {
		int got = can_move(t[i].mover, t[i].cap, t[i].target, t[i].file);

		if (got != t[i].want)
			snprintf(bad + strlen(bad), sizeof(bad) - strlen(bad), " %s: errno %d;", t[i].what, got);
	}
	CHECK("cgroup-perfis", !bad[0], "%zu casos,%s", n, bad[0] ? bad : " 3 permitidos e 6 negados");
}

/* ---------------------------------------------------- cgroups, PSI, afins */

static void test_resources(void)
{
	static const char *const fs[] = {
		"ext4", "erofs", "f2fs", "vfat", "exfat", "overlay", "fuse", "binder",
		"configfs", "pstore", "tracefs", "cgroup", "cgroup2",
	};
	char list[4096], missing[256] = "";
	int rc, rc2, fd;

	strncpy(list, get("/proc/filesystems"), sizeof(list) - 1);
	for (size_t i = 0; i < sizeof(fs) / sizeof(fs[0]); i++) {
		char want[32];

		snprintf(want, sizeof(want), "\t%s", fs[i]);
		if (!strstr(list, want)) {
			strcat(missing, " ");
			strcat(missing, fs[i]);
		}
	}
	CHECK("sistemas-de-arquivos", !missing[0], "ausentes:%s", missing[0] ? missing : " nenhum");

	mkdir("/dev/cpuset", 0755);
	mkdir("/dev/cpuctl", 0755);
	mkdir("/cg2", 0755);
	rc = mount("none", "/dev/cpuset", "cpuset", 0, NULL) ? -errno : 0;
	CHECK("cgroup-v1-cpuset", !rc && !access("/dev/cpuset/cpus", R_OK), "rc=%d", rc);
	rc = mount("none", "/dev/cpuctl", "cgroup", 0, "cpu") ? -errno : 0;
	mkdir("/dev/cpuctl/top-app", 0755);
	rc2 = put("/dev/cpuctl/top-app/cpu.uclamp.min", "20");
	CHECK("cgroup-v1-uclamp", !rc && !rc2, "mount=%d uclamp.min=%d", rc, rc2);
	test_profiles();
	rc = mount("none", "/cg2", "cgroup2", 0, "memory_recursiveprot") ? -errno : 0;
	mkdir("/cg2/uid_0", 0755);
	rc2 = put("/cg2/uid_0/cgroup.freeze", "1");
	CHECK("cgroup-v2-freezer", !rc && !rc2, "mount=%d freeze=%d", rc, rc2);

	fd = open("/proc/pressure/memory", O_RDWR | O_NONBLOCK | O_CLOEXEC);
	rc = fd < 0 ? -errno : write(fd, "some 70000 1000000", 19) < 0 ? -errno : 0;
	CHECK("psi-gatilho", rc == 0, "rc=%d", rc);
	close(fd);

	rc = prctl(PR_GET_SECCOMP);
	CHECK("seccomp", rc == 0, "PR_GET_SECCOMP=%d", rc);
}

/* --------------------------------------------- opções que a base já liga */

/*
 * O que o .config, a cmdline e o init do r8q pedem. Nada disto é ganho deste
 * repositório: o teste só confirma que o kernel aceita e usa cada valor.
 */
static void test_zram(void)
{
	const char *dev = "/dev/zram0", *algo = "/sys/block/zram0/comp_algorithm";
	const size_t size = 8 << 20, words = size / sizeof(uint32_t);
	uint32_t head[1024] = { 0 }, *p;
	unsigned long long stored = 0, packed = 0;
	size_t bad = 0;
	int rc, fd;

	rc = put(algo, "lz4");
	rc = rc ? rc : put("/sys/block/zram0/disksize", "64M");
	head[256] = 1;
	head[257] = (64 << 20) / sizeof(head) - 1;
	memcpy((char *)head + sizeof(head) - 10, "SWAPSPACE2", 10);
	fd = open(dev, O_WRONLY | O_CLOEXEC);
	if (!rc && (fd < 0 || write(fd, head, sizeof(head)) != sizeof(head)))
		rc = -errno;
	close(fd);
	if (!rc && swapon(dev, 0))
		rc = -errno;
	/* Sem os colchetes no texto: o run_vm.py corta o detalhe no primeiro. */
	CHECK("base-zram-lz4", !rc && strstr(get(algo), "[lz4]"), "rc=%d, lz4 em uso=%d", rc, !!strstr(get(algo), "[lz4]"));
	if (rc)
		return;

	p = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	for (size_t i = 0; i < words; i++)
		p[i] = i / 5 * 2654435761u;
	rc = madvise(p, size, MADV_PAGEOUT) ? -errno : 0;
	sscanf(get("/sys/block/zram0/mm_stat"), "%llu %llu", &stored, &packed);
	for (size_t i = 0; i < words; i++)
		bad += p[i] != (uint32_t)(i / 5 * 2654435761u);
	CHECK("base-zram-ida-e-volta", !rc && !bad && stored >= size / 2,
	      "rc=%d, %llu KiB em %llu KiB, %zu palavras erradas", rc, stored >> 10, packed >> 10, bad);
	munmap(p, size);
	swapoff(dev);
	put("/sys/block/zram0/reset", "1");
}

/* Anota (RTM_NEWNEIGH) ou procura (RTM_GETNEIGH) o endereço físico do roteador. */
static int neighbor(int type, int ifindex, int family, const char *ip)
{
	const unsigned char mac[] = { 2, 0, 0, 0, 0, 1 };
	struct {
		struct nlmsghdr h;
		struct ndmsg n;
		char attrs[64];
	} req = {
		.h = { NLMSG_LENGTH(sizeof(req.n)), type, NLM_F_REQUEST | NLM_F_ACK | NLM_F_CREATE | NLM_F_REPLACE, 1, 0 },
		.n = { .ndm_family = family, .ndm_ifindex = ifindex },
	};
	struct rtattr *a = (struct rtattr *)req.attrs;
	int len = family == AF_INET ? 4 : 16, fd = socket(AF_NETLINK, SOCK_RAW | SOCK_CLOEXEC, NETLINK_ROUTE), rc = -errno;
	char reply[512];

	a->rta_type = NDA_DST;
	a->rta_len = RTA_LENGTH(len);
	inet_pton(family, ip, RTA_DATA(a));
	req.h.nlmsg_len += RTA_SPACE(len);
	if (type == RTM_NEWNEIGH) {
		req.n.ndm_state = NUD_REACHABLE;
		a = (struct rtattr *)(req.attrs + RTA_SPACE(len));
		a->rta_type = NDA_LLADDR;
		a->rta_len = RTA_LENGTH(sizeof(mac));
		memcpy(RTA_DATA(a), mac, sizeof(mac));
		req.h.nlmsg_len += RTA_SPACE(sizeof(mac));
	} else {
		req.h.nlmsg_flags = NLM_F_REQUEST;
	}
	if (fd >= 0 && send(fd, &req, req.h.nlmsg_len, 0) > 0 && recv(fd, reply, sizeof(reply), 0) > 0) {
		struct nlmsghdr *h = (struct nlmsghdr *)reply;

		rc = h->nlmsg_type == NLMSG_ERROR ? ((struct nlmsgerr *)NLMSG_DATA(h))->error : 0;
	}
	close(fd);
	return rc;
}

/*
 * O init do r8q manda guardar o roteador quando o Wi-Fi cai por um instante ao trocar
 * de banda. O endereço tem de sair quando o Android deixa a rede, ou a rede seguinte
 * com o mesmo IP herdaria o roteador da anterior.
 */
static void test_neighbors(void)
{
	static const struct {
		int family;
		const char *name, *ip, *evict;
	} v[] = {
		{ AF_INET, "base-vizinhos-ipv4", "192.168.77.1", "/proc/sys/net/ipv4/conf/all/arp_evict_nocarrier" },
		{ AF_INET6, "base-vizinhos-ipv6", "fe80::1", "/proc/sys/net/ipv6/conf/all/ndisc_evict_nocarrier" },
	};
	struct ifreq ifr = { .ifr_name = "wtest0", .ifr_flags = IFF_TAP | IFF_NO_PI };
	int tap = open("/dev/net/tun", O_RDWR | O_CLOEXEC), s = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0), on = 1, off = 0;
	int added[2], found[2][3], index, rc;
	struct sockaddr_in *in = (struct sockaddr_in *)&ifr.ifr_addr;

	rc = tap < 0 || ioctl(tap, TUNSETIFF, &ifr) ? -errno : 0;
	in->sin_family = AF_INET;
	inet_pton(AF_INET, "192.168.77.2", &in->sin_addr);
	rc = rc ? rc : ioctl(s, SIOCSIFADDR, &ifr) ? -errno : 0;
	ifr.ifr_flags = IFF_UP;
	rc = rc ? rc : ioctl(s, SIOCSIFFLAGS, &ifr) ? -errno : 0;
	index = if_nametoindex("wtest0");
	for (int keep = 0; keep < 2; keep++) {
		ioctl(tap, TUNSETCARRIER, &on);
		usleep(100000);
		for (int i = 0; i < 2; i++) {
			put(v[i].evict, keep ? "0" : "1");
			added[i] = neighbor(RTM_NEWNEIGH, index, v[i].family, v[i].ip);
		}
		ioctl(tap, TUNSETCARRIER, &off);
		/* O kernel avisa a queda por uma fila, em até um segundo. */
		for (int tries = 30; tries-- && strcmp(get("/sys/class/net/wtest0/operstate"), "down"); usleep(100000))
			;
		usleep(100000);
		for (int i = 0; i < 2; i++)
			found[i][keep] = neighbor(RTM_GETNEIGH, index, v[i].family, v[i].ip);
	}
	/* O stopAllIP() do IpClient faz isto ao sair de uma rede. Lido no Android 15: o do 17 não estava ao alcance. */
	inet_pton(AF_INET, "0.0.0.0", &in->sin_addr);
	in->sin_family = AF_INET;
	ioctl(s, SIOCSIFADDR, &ifr);
	put("/proc/sys/net/ipv6/conf/wtest0/disable_ipv6", "1");
	for (int i = 0; i < 2; i++) {
		found[i][2] = neighbor(RTM_GETNEIGH, index, v[i].family, v[i].ip);
		CHECK(v[i].name, !rc && !added[i] && found[i][0] == -ENOENT && !found[i][1] && found[i][2] == -ENOENT,
		      "rc=%d, cadastro=%d, padrão=%d, com o ajuste=%d, fora da rede=%d", rc, added[i], found[i][0], found[i][1], found[i][2]);
	}
	close(s);
	close(tap);
}

static void test_base_options(const char *cmdline)
{
	static const struct {
		const char *name, *path, *set, *want;
	} o[] = {
		{ "base-tcp-bbr", "/proc/sys/net/ipv4/tcp_congestion_control", NULL, "bbr" },
		{ "base-fila-fq", "/proc/sys/net/core/default_qdisc", NULL, "fq" },
		{ "base-page-cluster", "/proc/sys/vm/page-cluster", "0", "0" },
		{ "base-uclamp-rt", "/proc/sys/kernel/sched_util_clamp_min_rt_default", "256", "256" },
		{ "base-cpuidle-teo", "/sys/devices/system/cpu/cpuidle/current_governor", NULL, "teo" },
	};

	for (size_t i = 0; i < sizeof(o) / sizeof(o[0]); i++) {
		int rc = o[i].set ? put(o[i].path, o[i].set) : 0;

		if (!strcmp(o[i].want, "teo") && !strstr(cmdline, "cpuidle.governor=teo"))
			result(o[i].name, "SKIP", "a cmdline não pede");
		else
			CHECK(o[i].name, !rc && !strcmp(get(o[i].path), o[i].want), "rc=%d valor=%s", rc, get(o[i].path));
	}
	/* O disco do aparelho é UFS. Um loop basta para saber se o kernel tem o escalonador. */
	put("/sys/block/loop0/queue/scheduler", "kyber");
	CHECK("base-disco-kyber", strstr(get("/sys/block/loop0/queue/scheduler"), "[kyber]"), "em uso=%d",
	      !!strstr(get("/sys/block/loop0/queue/scheduler"), "[kyber]"));
	CHECK("base-mglru", strtoul(get("/sys/kernel/mm/lru_gen/enabled"), NULL, 16) & 1, "%s",
	      get("/sys/kernel/mm/lru_gen/enabled"));
	test_zram();
	test_neighbors();
}

/* ------------------------------------------------------------ USB gadget */

#define G "/config/usb_gadget/g1"
#define USB_AUTH "/sys/module/usbcore/parameters/authorized_default"
#define XHCI "/sys/bus/pci/drivers/xhci_hcd/"

/*
 * Como o host recebeu o dispositivo deste fabricante: 1 configurado, 0 barrado,
 * -1 não apareceu. Um dispositivo barrado enumera, mas fica sem configuração e
 * nenhum driver de interface chega a vê-lo.
 */
static int usb_seen(const char *vendor)
{
	const char *base = "/sys/bus/usb/devices";
	int found = -1;

	for (int tries = 50; tries-- && found < 1; usleep(100000)) {
		DIR *d = opendir(base);
		struct dirent *e;
		char path[320];

		while (d && (e = readdir(d))) {
			snprintf(path, sizeof(path), "%s/%s/idVendor", base, e->d_name);
			if (strcmp(get(path), vendor))
				continue;
			snprintf(path, sizeof(path), "%s/%s/bConfigurationValue", base, e->d_name);
			found = get(path)[0] != 0;
		}
		if (d)
			closedir(d);
		/* Dá um segundo para uma configuração tardia aparecer. */
		if (found == 0 && tries > 10)
			tries = 10;
	}
	return found;
}

/*
 * No r8q o xHCI nasce quando a porta vira host. Aqui o xHCI virtual sai e volta,
 * com o dispositivo do QEMU sempre ligado nele.
 */
static int usb_new_host(void)
{
	static char dev[32];
	DIR *d = dev[0] ? NULL : opendir(XHCI);
	struct dirent *e;
	int rc;

	while (d && (e = readdir(d)))
		if (!strncmp(e->d_name, "0000:", 5))
			strncpy(dev, e->d_name, sizeof(dev) - 1);
	if (d)
		closedir(d);
	if (!dev[0])
		return -ENODEV;
	rc = put(XHCI "unbind", dev);
	usleep(100000);
	return rc ? rc : put(XHCI "bind", dev);
}

/*
 * O HAL de USB do LineageOS bloqueia dispositivos por /proc/sys/kernel/deny_new_usb,
 * que não existe neste kernel. O r8q usa o parâmetro do próprio usbcore.
 */
static void test_usb_lock(const char *udc)
{
	const char *tablet = "0627";
	int free_port, open_port, blocked, after, rc;
	char initial[8];

	strncpy(initial, get(USB_AUTH), sizeof(initial) - 1);
	initial[sizeof(initial) - 1] = 0;
	free_port = usb_seen(tablet);
	if (free_port < 0) {
		result("usb-bloqueio", "SKIP", "sem xHCI virtual");
		return;
	}
	CHECK("usb-host-livre", free_port == 1 && !strcmp(initial, "1"),
	      "padrão=%s configurado=%d deny_new_usb=%s", initial, free_port,
	      access("/proc/sys/kernel/deny_new_usb", F_OK) ? "ausente" : "presente");

	rc = put(USB_AUTH, "0");
	open_port = put(G "/UDC", udc) ? -1 : usb_seen("18d1");
	put(G "/UDC", "\n");
	CHECK("usb-bloqueio-limite", !rc && open_port == 1,
	      "rc=%d um host que já existia continua aceitando: configurado=%d", rc, open_port);

	rc = usb_new_host();
	blocked = usb_seen(tablet);
	CHECK("usb-bloqueio", !rc && blocked == 0, "host novo rc=%d configurado=%d", rc, blocked);

	rc = put(USB_AUTH, "1");
	rc = rc ? rc : usb_new_host();
	after = usb_seen(tablet);
	CHECK("usb-desbloqueio", !rc && after == 1, "host novo rc=%d configurado=%d", rc, after);
}

#define ANDROID_USB "/sys/class/android_usb/android"

static int usb_make(void)
{
	return mkdir("/config/usb_gadget/g2", 0755) ? -errno : 0;
}

static int usb_drop(void)
{
	return rmdir("/config/usb_gadget/g2") ? -errno : 0;
}

/*
 * Cada gadget tem um dispositivo android%d, que avisa o Android do estado do
 * cabo. Remover um gadget não pode levar o dispositivo do outro: o aviso
 * seguinte usaria memória já liberada.
 */
static void test_usb_second(void)
{
	int made = usb_make(), had = !access(ANDROID_USB "1", F_OK), dropped = usb_drop();
	int first = !access(ANDROID_USB "0", F_OK), second = !access(ANDROID_USB "1", F_OK);

	CHECK("usb-segundo-gadget", !made && had && !dropped && first && !second,
	      "criou=%d removeu=%d, depois android0 %s e android1 %s", made, dropped,
	      first ? "existe" : "sumiu", second ? "ficou" : "saiu");
	test_no_memory("usb-criar-sem-memoria", usb_make, usb_drop);
	if (!usb_make())
		test_no_memory("usb-remover-sem-memoria", usb_drop, usb_make);
	usb_drop();
}

static void test_usb(void)
{
	const char *state = ANDROID_USB "0/state", *udc = "dummy_udc.0";
	int first, second, bind, gone, tries = 50;
	char seen[64];

	if (mount("configfs", "/config", "configfs", 0, NULL)) {
		result("usb-configfs", "FAIL", "mount errno=%d", errno);
		return;
	}
	mkdir(G, 0755);
	put(G "/idVendor", "0x18d1");
	put(G "/idProduct", "0x4ee7");
	mkdir(G "/strings/0x409", 0755);
	mkdir(G "/configs/b.1", 0755);
	mkdir(G "/functions/ncm.gs9", 0755);
	first = symlink(G "/functions/ncm.gs9", G "/configs/b.1/f1") ? errno : 0;
	second = symlink(G "/functions/ncm.gs9", G "/configs/b.1/f1") ? errno : 0;
	CHECK("usb-link-repetido", !first && second == EEXIST, "primeiro=%d segundo=%d (EEXIST=%d)",
	      first, second, EEXIST);
	/* O tipo functionfs só aparece depois da primeira função ffs. */
	mkdir(G "/functions/ffs.adb", 0755);
	mkdir("/dev/usb-ffs", 0755);
	bind = mount("adb", "/dev/usb-ffs", "functionfs", 0, "rmode=0770,fmode=0660,uid=2000,gid=2000,no_disconnect=1") ? errno : 0;
	CHECK("usb-functionfs", !bind && !access("/dev/usb-ffs/ep0", F_OK), "mount errno=%d", bind);
	if (access("/sys/class/udc/dummy_udc.0", F_OK)) {
		result("usb-uevent", "SKIP", "sem UDC virtual");
		return;
	}
	bind = put(G "/UDC", udc);
	do {
		strncpy(seen, get(state), sizeof(seen) - 1);
		if (!strcmp(seen, "CONFIGURED"))
			break;
		usleep(100000);
	} while (tries--);
	put(G "/UDC", "\n");
	usleep(200000);
	gone = !strcmp(get(state), "DISCONNECTED");
	CHECK("usb-uevent", !bind && !strcmp(seen, "CONFIGURED") && gone,
	      "bind=%d ligado=%s desligado=%s", bind, seen, get(state));
	test_usb_lock(udc);
	test_usb_second();
}

/* ---------------------------------------------------------- proteções */

static const char *lkdtm = "/sys/kernel/debug/provoke-crash/DIRECT";

static int lkdtm_ready(void)
{
	mount("debugfs", "/sys/kernel/debug", "debugfs", 0, NULL);
	return !access(lkdtm, W_OK);
}

/*
 * Provoca falhas com o LKDTM. Uma proteção ativa mata o processo que provocou;
 * sem ela o LKDTM sobrevive e escreve FAIL no log do kernel. Roda num boot só
 * seu, com o pseudo-NMI desligado: com ele ligado, um BRK no kernel deixa a CPU
 * sem interrupções depois que o processo morre.
 */
static void test_protections(void)
{
	static const struct { const char *trigger, *name; } t[] = {
		{ "CFI_FORWARD_PROTO", "protecao-cfi" },
		{ "FORTIFY_STR_MEMBER", "protecao-fortify" },
		{ "WRITE_RO", "protecao-rodata" },
		{ "EXEC_DATA", "protecao-dados-nx" },
		{ "USERCOPY_SLAB_SIZE_TO", "protecao-usercopy" },
	};

	if (!lkdtm_ready()) {
		result("protecoes", "SKIP", "kernel sem LKDTM");
		return;
	}
	put("/proc/sys/kernel/panic_on_oops", "0");
	for (size_t i = 0; i < sizeof(t) / sizeof(t[0]); i++) {
		int status = 0;
		pid_t pid = fork();

		if (!pid)
			_exit(put(lkdtm, t[i].trigger) ? 2 : 0);
		waitpid(pid, &status, 0);
		CHECK(t[i].name, WIFSIGNALED(status), "%s: %s", t[i].trigger,
		      WIFSIGNALED(status) ? "barrado" : "passou");
	}
	/* Este não mata o processo. O LKDTM diz no log se o retorno foi desviado. */
	put(lkdtm, "CFI_BACKWARD");
}

/* 1 se algum arquivo do pstore com esse prefixo tem o texto, 0 se nenhum tem, -1 se não há arquivo. */
static int saved_log(const char *prefix, const char *text)
{
	DIR *d = opendir("/sys/fs/pstore");
	char *buf = malloc(1 << 20), path[300];
	struct dirent *e;
	int found = -1;

	while (d && buf && (e = readdir(d))) {
		size_t size = 0;
		ssize_t n;
		int fd;

		if (strncmp(e->d_name, prefix, strlen(prefix)))
			continue;
		snprintf(path, sizeof(path), "/sys/fs/pstore/%s", e->d_name);
		fd = open(path, O_RDONLY | O_CLOEXEC);
		while (fd >= 0 && (n = read(fd, buf + size, (1 << 20) - size)) > 0)
			size += n;
		close(fd);
		if (found < 1)
			found = memmem(buf, size, text, strlen(text)) != NULL;
	}
	if (d)
		closedir(d);
	free(buf);
	return found;
}

/* Depois da queda a VM volta com a mesma memória, como o aparelho em um reinício a quente. */
static int test_crash_log(void)
{
	int record, console;

	mount("pstore", "/sys/fs/pstore", "pstore", 0, NULL);
	record = saved_log("dmesg-ramoops", "kernel BUG at");
	console = saved_log("console-ramoops", "Kernel panic - not syncing");
	if (record < 0 && console < 0)
		return 0;
	CHECK("log-da-queda", record == 1, "registro do panic %s", record == 1 ? "lido" : record ? "ausente" : "sem o BUG");
	CHECK("console-da-queda", console == 1, "console %s", console == 1 ? "até o panic" : console ? "ausente" : "sem o panic");
	return 1;
}

/* Um BUG no kernel tem que virar panic e reinício, não uma tela congelada. */
static void test_crash(void)
{
	if (!lkdtm_ready()) {
		result("queda", "SKIP", "kernel sem LKDTM");
		return;
	}
	if (!fork())
		_exit(put(lkdtm, "BUG"));
	sleep(4);
	/* Só chega aqui se o kernel seguiu depois do oops. */
	result("queda", "FAIL", "o kernel continuou depois de um BUG");
}

/* O init do Android sai assim quando desiste, sem deixar recado na misc. */
static void restart_to_recovery(void)
{
	/* Um kernel que seguiu depois do BUG pode travar no meio do reinício normal. */
	if (!fork()) {
		sleep(10);
		_exit(put("/proc/sysrq-trigger", "b"));
	}
	sync();
	syscall(SYS_reboot, LINUX_REBOOT_MAGIC1, LINUX_REBOOT_MAGIC2, LINUX_REBOOT_CMD_RESTART2, "recovery");
}

/* ------------------------------------------------------ troca de raiz */

/*
 * O primeiro estágio do Android move a raiz e faz chroot. O kernel tem que
 * seguir o PID 1, senão procura /vendor/firmware na raiz antiga e nem a GPU
 * nem o Wi-Fi sobem. O arquivo abaixo só existe na raiz nova.
 */
static void test_switch_root(void)
{
	const char *root = "/newroot", *text = "firmware da raiz nova";
	const char *trigger = "/sys/devices/virtual/misc/test_firmware/trigger_request";
	int fd, rc, missing;

	mkdir(root, 0755);
	if (mount("tmpfs", root, "tmpfs", 0, NULL))
		return;
	mkdir("/newroot/sys", 0755);
	mkdir("/newroot/dev", 0755);
	mkdir("/newroot/vendor", 0755);
	mkdir("/newroot/vendor/firmware", 0755);
	fd = open("/newroot/vendor/firmware/r8q-vm.bin", O_WRONLY | O_CREAT, 0644);
	rc = write(fd, text, strlen(text));
	close(fd);
	if (access(trigger, W_OK)) {
		result("firmware-apos-troca-de-raiz", "SKIP", "kernel sem TEST_FIRMWARE");
		return;
	}
	missing = put(trigger, "r8q-vm.bin");
	mount("/sys", "/newroot/sys", NULL, MS_MOVE, NULL);
	mount("/dev", "/newroot/dev", NULL, MS_MOVE, NULL);
	if (chdir(root) || mount(root, "/", NULL, MS_MOVE, NULL) || chroot(".") || chdir("/")) {
		result("firmware-apos-troca-de-raiz", "FAIL", "chroot errno=%d", errno);
		return;
	}
	rc = put(trigger, "r8q-vm.bin");
	CHECK("firmware-apos-troca-de-raiz", missing && !rc && !strcmp(get("/dev/test_firmware"), text),
	      "antes=%d depois=%d", missing, rc);
}

int main(void)
{
	static const char *const dirs[] = { "/proc", "/sys", "/dev", "/config", "/tmp" };
	int have_policy;
	char *cmdline;

	for (size_t i = 0; i < sizeof(dirs) / sizeof(dirs[0]); i++)
		mkdir(dirs[i], 0755);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
	{
		int fd = open("/dev/console", O_RDWR);

		if (fd >= 0) {
			dup2(fd, 0);
			dup2(fd, 1);
			dup2(fd, 2);
		}
	}
	printf("\nVM %s\n", get("/proc/version"));
	cmdline = strdup(get("/proc/cmdline"));
	printf("CMDLINE %s\n", cmdline);

	/* As falhas provocadas ficam em boots separados, ver run_vm.py. */
	if (strstr(cmdline, "r8qvm.modo=protecoes")) {
		test_protections();
		goto out;
	}
	if (strstr(cmdline, "r8qvm.modo=queda")) {
		insmod("/pmic/fake_pmic.ko", "");
		if (!test_crash_log())
			test_crash();
		restart_to_recovery();
	}

	have_policy = !load_policy();
	if (mount("bpf", "/sys/fs/bpf", "bpf", MS_NODEV | MS_NOEXEC | MS_NOSUID, NULL))
		result("bpffs", "FAIL", "mount errno=%d", errno);
	test_netbpfload();
	test_bpf_labels(have_policy);

	mkdir("/dev/binderfs", 0755);
	if (mount("binder", "/dev/binderfs", "binder", 0, "stats=global")) {
		result("binderfs", "FAIL", "mount errno=%d", errno);
	} else {
		test_binder("/dev/binderfs/binder");
		test_binder("/dev/binderfs/hwbinder");
		test_binder("/dev/binderfs/vndbinder");
	}
	test_shared_memory();
	test_resources();
	test_base_options(cmdline);
	test_usb();
	test_charger();
	test_modules();
	test_leaks();
	test_switch_root();

out:
	printf("TEST fim PASS\n");
	fflush(stdout);
	sync();
	reboot(RB_POWER_OFF);
	for (;;)
		pause();
}
