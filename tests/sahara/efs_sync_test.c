// SPDX-License-Identifier: Apache-2.0
/*
 * Exercita a gravação das cópias da EFS do modem pelo sdx55_sahara do r8q, sem
 * aparelho. O modem é uma thread do outro lado de um socketpair e as partições
 * são arquivos em um diretório temporário.
 *
 * O serviço entra por #include, sem alteração. SAHARA_SOURCE vem do run.sh, e
 * HANDLE_EFS_DEBUG também, porque o original recebe um buffer a mais.
 */
#include <fcntl.h>
#include <signal.h>

static int partition_open(const char *path, int flags, ...);
static int test_fsync(int fd);
#define open(...) partition_open(__VA_ARGS__)
#define fsync(fd) test_fsync(fd)
#define main sahara_main
#include SAHARA_SOURCE
#undef main
#undef fsync
#undef open

#define PART_SIZE (3 * 1024 * 1024)
#define EFS_SIZE (2 * 1024 * 1024 + 4096)
#define BASE 0x80000000ULL

static char dir[] = "/tmp/r8q-efs-XXXXXX";
static bool fsync_fails;
static int failures, checks;

static void part_file(char *out, size_t size, const char *path)
{
	const char *name = strrchr(path, '/');

	snprintf(out, size, "%s/%s", dir, name ? name + 1 : path);
}

/* Só as três partições da EFS existem; qualquer outro caminho é um erro. */
static int partition_open(const char *path, int flags, ...)
{
	char file[512];

	if (strncmp(path, "/dev/block/by-name/mdm1m9kefs", 29)) {
		fprintf(stderr, "abertura inesperada: %s\n", path);
		exit(3);
	}
	part_file(file, sizeof(file), path);
	return open(file, flags);
}

static int test_fsync(int fd)
{
	(void)fd;
	if (fsync_fails) {
		errno = EIO;
		return -1;
	}
	return 0;
}

struct modem {
	int fd;
	int regions;		/* cópias anunciadas na tabela */
	uint64_t claimed;	/* tamanho anunciado de cada cópia */
	uint64_t die_after;	/* bytes de cópia enviados antes de cair */
	bool is_64bit, reset;
};

static uint8_t content(int region, uint64_t off)
{
	return (uint8_t)(0xa0 + region * 16 + (off / 4096) % 13);
}

/* Responde às leituras de memória como o modo de depuração do Sahara. */
static void *modem_main(void *arg)
{
	struct modem *m = arg;
	uint8_t table[4 * sizeof(struct sahara_debug_entry64)] = { 0 };
	size_t entry = m->is_64bit ? sizeof(struct sahara_debug_entry64) :
				     sizeof(struct sahara_debug_entry32);
	uint64_t sent = 0;

	for (int i = 0; i < m->regions; i++) {
		char name[SAHARA_TABLE_STR_LEN] = { 0 };

		snprintf(name, sizeof(name), "m9kefs%d", i + 1);
		if (m->is_64bit) {
			struct sahara_debug_entry64 e = { .addr = BASE * (i + 1), .len = m->claimed };

			memcpy(e.filename, name, sizeof(name));
			memcpy(table + i * entry, &e, entry);
		} else {
			struct sahara_debug_entry32 e = { .addr = (uint32_t)(0x10000000 * (i + 1)),
							  .len = (uint32_t)m->claimed };

			memcpy(e.filename, name, sizeof(name));
			memcpy(table + i * entry, &e, entry);
		}
	}

	for (;;) {
		struct sahara_hdr hdr;
		uint64_t addr, len;

		if (read_exact(m->fd, &hdr, sizeof(hdr)) <= 0)
			break;
		if (hdr.cmd == SAHARA_RESET_CMD) {
			m->reset = true;
			continue;
		}
		if (m->is_64bit) {
			uint64_t a[2];

			if (read_exact(m->fd, a, sizeof(a)) <= 0)
				break;
			addr = a[0], len = a[1];
		} else {
			uint32_t a[2];

			if (read_exact(m->fd, a, sizeof(a)) <= 0)
				break;
			addr = a[0], len = a[1];
		}
		if (addr < 0x10000000) {
			write_exact(m->fd, table + addr, len);
			continue;
		}

		uint64_t step = m->is_64bit ? BASE : 0x10000000;
		int region = (int)(addr / step) - 1;
		uint8_t *data = malloc(len);

		for (uint64_t i = 0; i < len; i++)
			data[i] = content(region, addr % step + i);
		if (sent + len > m->die_after) {
			write_exact(m->fd, data, m->die_after - sent);
			free(data);
			break;
		}
		write_exact(m->fd, data, len);
		sent += len;
		free(data);
	}
	/* Como o mhi_uci: entrega o que já chegou e depois só devolve erro. */
	shutdown(m->fd, SHUT_RDWR);
	return NULL;
}

/* 0 intacta, 1 cópia nova completa, 2 misturada. */
static int state(int region)
{
	static uint8_t buf[PART_SIZE];
	char name[32], file[512];
	bool old = true, fresh = true;
	int fd;

	snprintf(name, sizeof(name), "/mdm1m9kefs%d", region + 1);
	part_file(file, sizeof(file), name);
	fd = open(file, O_RDONLY);
	if (fd < 0 || read_exact(fd, buf, sizeof(buf)) <= 0)
		exit(3);
	close(fd);
	for (size_t i = 0; i < sizeof(buf); i++) {
		if (buf[i] != 0x11 + region)
			old = false;
		if (buf[i] != (i < EFS_SIZE ? content(region, i) : 0x11 + region))
			fresh = false;
	}
	return old ? 0 : fresh ? 1 : 2;
}

/* Executa uma sincronização e devolve quantas cópias o log diz que gravou. */
static int sync_logged(struct modem *m, int fd, int *rc)
{
	static char log[8192];
	size_t entry = m->is_64bit ? sizeof(struct sahara_debug_entry64) :
				     sizeof(struct sahara_debug_entry32);
	int saved = dup(1), file = fileno(tmpfile()), synced = 0;
	ssize_t size;

	fflush(stdout);
	dup2(file, 1);
	*rc = HANDLE_EFS_DEBUG(fd, m->is_64bit, 0, m->regions * entry);
	fflush(stdout);
	dup2(saved, 1);
	close(saved);
	size = pread(file, log, sizeof(log) - 1, 0);
	log[size > 0 ? size : 0] = 0;
	for (char *p = log; (p = strstr(p, "Synced EFS region")); p++)
		synced++;
	return synced;
}

/* want: estado final de cada partição. synced: cópias que o log pode afirmar. */
static void run(const char *name, struct modem m, const int *want, int synced)
{
	static const char *const label[] = { "intacta", "nova", "MISTURADA" };
	static uint8_t fill[PART_SIZE];
	int sv[2], rc, got[3], logged;
	pthread_t tid;
	bool ok;

	for (int i = 0; i < 3; i++) {
		char part[32], file[512];
		int fd;

		snprintf(part, sizeof(part), "/mdm1m9kefs%d", i + 1);
		part_file(file, sizeof(file), part);
		memset(fill, 0x11 + i, sizeof(fill));
		fd = open(file, O_WRONLY | O_CREAT | O_TRUNC, 0600);
		if (fd < 0 || write_exact(fd, fill, sizeof(fill)))
			exit(3);
		close(fd);
	}
	if (socketpair(AF_UNIX, SOCK_STREAM, 0, sv))
		exit(3);
	m.fd = sv[1];
	pthread_create(&tid, NULL, modem_main, &m);
	logged = sync_logged(&m, sv[0], &rc);
	shutdown(sv[0], SHUT_RDWR);
	pthread_join(tid, NULL);
	close(sv[0]);
	close(sv[1]);

	for (int i = 0; i < 3; i++)
		got[i] = state(i);
	ok = !memcmp(got, want, sizeof(got)) && logged == synced;
	checks++;
	failures += !ok;
	printf("%s  %s: rc=%d efs1=%s efs2=%s efs3=%s, o log afirma %d de %d\n", ok ? "PASS" : "FAIL",
	       name, rc, label[got[0]], label[got[1]], label[got[2]], logged, synced);
}

int main(void)
{
	const uint64_t all = UINT64_MAX;

	signal(SIGPIPE, SIG_IGN);
	if (!mkdtemp(dir))
		return 3;

	run("uma-copia", (struct modem){ .regions = 1, .claimed = EFS_SIZE, .die_after = all },
	    (int[]){ 1, 0, 0 }, 1);
	run("tres-copias-64-bits", (struct modem){ .regions = 3, .claimed = EFS_SIZE, .die_after = all,
						    .is_64bit = true }, (int[]){ 1, 1, 1 }, 3);
	run("modem-cai-no-meio", (struct modem){ .regions = 1, .claimed = EFS_SIZE, .die_after = EFS_SIZE / 2 },
	    (int[]){ 0, 0, 0 }, 0);
	run("modem-cai-na-segunda", (struct modem){ .regions = 2, .claimed = EFS_SIZE, .is_64bit = true,
						     .die_after = EFS_SIZE + EFS_SIZE / 3 }, (int[]){ 1, 0, 0 }, 1);
	run("maior-que-a-particao", (struct modem){ .regions = 1, .claimed = PART_SIZE + 4096, .die_after = all },
	    (int[]){ 0, 0, 0 }, 0);
	fsync_fails = true;
	run("disco-recusa", (struct modem){ .regions = 1, .claimed = EFS_SIZE, .die_after = all },
	    (int[]){ 1, 0, 0 }, 0);

	for (int i = 0; i < 3; i++) {
		char part[32], file[512];

		snprintf(part, sizeof(part), "/mdm1m9kefs%d", i + 1);
		part_file(file, sizeof(file), part);
		unlink(file);
	}
	rmdir(dir);
	printf("%d verificações, %d falhas\n", checks, failures);
	return failures != 0;
}
