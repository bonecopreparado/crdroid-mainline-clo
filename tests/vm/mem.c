// SPDX-License-Identifier: Apache-2.0
/*
 * PID 1 da VM de memória. Confere cada página que passa pela zram e pelo reclaim, e compara o custo
 * e as escolhas de dois kernels. Cada linha tem uma destas formas:
 *     TEST <nome> PASS|FAIL|SKIP <detalhe>
 *     MEDE <nome> <valor> <unidade>
 *
 * Cinco partes, uma por boot, em r8qmem.parte=:
 *   integridade  processos disputando mais memória do que existe, com fork, memfd, madvise, cgroups
 *                que morrem e o MGLRU desligado e religado no meio. Toda página é conferida.
 *   custo        instruções por página para sair e voltar da zram, com uma CPU e -icount
 *   inversao     quanto um leitor de prioridade alta espera enquanto outros comprimem, com -icount
 *   refault      apps que voltam ao primeiro plano com pouca memória: quantas páginas são relidas
 *   sonda        roda tools/mem_probe.c em arm64: prova que ela funciona, não mede nada
 *
 * Instrução não é tempo do telefone: falta de cache, DDR e UFS ficam de fora.
 */
#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/swap.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define PAGE 4096UL
#define MB (1UL << 20)
#define CG "/sys/fs/cgroup/"

static void say(const char *kind, const char *name, const char *fmt, ...)
{
	va_list ap;

	printf("%s %s ", kind, name);
	va_start(ap, fmt);
	vprintf(fmt, ap);
	va_end(ap);
	printf("\n");
	fflush(stdout);
}
#define CHECK(name, ok, fmt, ...) say("TEST", name, "%s " fmt, (ok) ? "PASS" : "FAIL", ##__VA_ARGS__)
#define MEDE(name, unit, value) say("MEDE", name, "%.3f %s", (double)(value), unit)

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

static char *get(const char *path)
{
	static char buf[1 << 16];
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	ssize_t n, all = 0;

	buf[0] = 0;
	if (fd < 0)
		return buf;
	while ((n = read(fd, buf + all, sizeof(buf) - 1 - all)) > 0)
		all += n;
	close(fd);
	buf[all] = 0;
	if (all && buf[all - 1] == '\n')
		buf[all - 1] = 0;
	return buf;
}

static long now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000000000L + t.tv_nsec;
}

static void until(long t)
{
	struct timespec ts = { t / 1000000000L, t % 1000000000L };

	while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, NULL) == EINTR)
		;
}

/* Contadores de /proc/vmstat que contam a história do reclaim. */
static const char *const COUNTERS[] = {
	"pgmajfault", "pswpin", "pswpout", "workingset_refault_anon", "workingset_refault_file",
	"workingset_activate_anon", "workingset_activate_file", "pgscan_kswapd", "pgscan_direct",
	"pgsteal_kswapd", "pgsteal_direct", "allocstall_normal", "allocstall_movable", "oom_kill",
};
#define NCOUNTERS (sizeof(COUNTERS) / sizeof(COUNTERS[0]))

static void counters(long *out)
{
	char *text = get("/proc/vmstat"), *line, *rest = text;

	memset(out, 0, NCOUNTERS * sizeof(*out));
	while ((line = strsep(&rest, "\n")))
		for (unsigned int i = 0; i < NCOUNTERS; i++) {
			size_t n = strlen(COUNTERS[i]);

			if (!strncmp(line, COUNTERS[i], n) && line[n] == ' ')
				out[i] = atol(line + n);
		}
}

static long counter(const long *v, const char *name)
{
	for (unsigned int i = 0; i < NCOUNTERS; i++)
		if (!strcmp(COUNTERS[i], name))
			return v[i];
	return -1;
}

/* ---- conteúdo das páginas ---- */

static uint64_t mix(uint64_t x)
{
	x ^= x >> 30;
	x *= 0xbf58476d1ce4e5b9ULL;
	x ^= x >> 27;
	x *= 0x94d049bb133111ebULL;
	return x ^ x >> 31;
}

/*
 * O conteúdo sai do dono, da página e da versão, então dá para conferir sem guardar cópia. Uma em
 * oito não comprime e uma em oito é toda igual, como no heap de um app. O resto cai para perto de um terço.
 */
static void fill(uint64_t *p, uint64_t owner, uint64_t page, uint64_t version)
{
	uint64_t seed = mix(owner << 48 ^ page << 16 ^ version ^ 0x9e3779b97f4a7c15ULL), kind = page & 7;

	for (unsigned int i = 0; i < PAGE / 8; i++) {
		if (kind == 0) {
			seed = mix(seed + i);
			p[i] = seed;
		} else if (kind == 1) {
			p[i] = seed;
		} else if (i % 8 < 2) {
			seed = mix(seed + i);
			p[i] = seed;
		} else {
			p[i] = page + version;
		}
	}
}

static int intact(const uint64_t *p, uint64_t owner, uint64_t page, uint64_t version)
{
	static __thread uint64_t want[PAGE / 8];

	fill(want, owner, page, version);
	return !memcmp(p, want, PAGE);
}

/* ---- integridade ---- */

struct shared {
	long bad, visits, forks, moves, apps, reused;
	int stop;
};
static struct shared *shared;

static uint32_t draw(uint64_t *state)
{
	*state = mix(*state + 0x9e3779b97f4a7c15ULL);
	return *state >> 32;
}

static void report_bad(const char *where, uint64_t owner, uint64_t page, uint64_t version)
{
	if (__atomic_fetch_add(&shared->bad, 1, __ATOMIC_RELAXED) < 5)
		say("RUIM", where, "dono %lu página %lu versão %lu", (unsigned long)owner, (unsigned long)page, (unsigned long)version);
}

static void enter(const char *cgroup)
{
	char path[128], pid[16];

	snprintf(path, sizeof(path), CG "%s", cgroup);
	mkdir(path, 0755);
	strcat(path, "/cgroup.procs");
	snprintf(pid, sizeof(pid), "%d", getpid());
	put(path, pid);
}

/* Um processo que usa mais memória do que lhe cabe e confere tudo o que lê. */
static void hog(int owner, unsigned long pages, long visits, int memfd)
{
	uint64_t rng = owner * 7919 + 1;
	uint32_t *version = calloc(pages, sizeof(*version));
	unsigned char *area, *moved;
	char name[16];

	snprintf(name, sizeof(name), "app%d", owner);
	enter(name);
	/* Um dos donos usa memfd, que também vai para a swap, por outro caminho. */
	area = mmap(NULL, pages * PAGE, PROT_READ | PROT_WRITE, memfd < 0 ? MAP_PRIVATE | MAP_ANONYMOUS : MAP_SHARED, memfd, 0);
	if (area == MAP_FAILED)
		_exit(3);
	for (unsigned long i = 0; i < pages; i++)
		fill((uint64_t *)(area + i * PAGE), owner, i, 0);
	for (long n = 0; n < visits; n++) {
		/* Metade das visitas cai em um oitavo das páginas, que fica quente. */
		unsigned long i = draw(&rng) % (n & 1 ? pages : pages / 8);
		uint64_t *p = (uint64_t *)(area + i * PAGE);

		if (!intact(p, owner, i, version[i]))
			report_bad("visita", owner, i, version[i]);
		if (draw(&rng) & 1)
			fill(p, owner, i, ++version[i]);
		if (n % 512 == 511) {
			unsigned long at = draw(&rng) % (pages - 256);

			switch (draw(&rng) % 5) {
			case 0:
				madvise(area + at * PAGE, 256 * PAGE, MADV_PAGEOUT);
				break;
			case 1:
				madvise(area + at * PAGE, 256 * PAGE, MADV_COLD);
				break;
			case 2: {
				pid_t child = fork();

				if (!child) { /* a cópia do filho não pode vazar para o pai */
					for (unsigned long k = at; k < at + 64; k++) {
						if (!intact((uint64_t *)(area + k * PAGE), owner, k, version[k]))
							report_bad("filho", owner, k, version[k]);
						if (memfd < 0)
							memset(area + k * PAGE, 0xa5, PAGE);
					}
					_exit(0);
				}
				if (child > 0)
					waitpid(child, NULL, 0);
				__atomic_fetch_add(&shared->forks, 1, __ATOMIC_RELAXED);
				break;
			}
			case 3: /* muda de endereço com parte das páginas na swap */
				moved = mremap(area, pages * PAGE, pages * PAGE, MREMAP_MAYMOVE | MREMAP_FIXED, area + (n & 512 ? 1 : -1) * (1L << 32));
				if (moved != MAP_FAILED)
					area = moved;
				__atomic_fetch_add(&shared->moves, 1, __ATOMIC_RELAXED);
				break;
			default:
				msync(area + at * PAGE, 256 * PAGE, MS_ASYNC);
			}
		}
		__atomic_fetch_add(&shared->visits, 1, __ATOMIC_RELAXED);
	}
	for (unsigned long i = 0; i < pages; i++)
		if (!intact((uint64_t *)(area + i * PAGE), owner, i, version[i]))
			report_bad("fim", owner, i, version[i]);
	_exit(0);
}

/* Apps que abrem e morrem: o cgroup some com páginas dele ainda na memória e na swap. */
static void churn(void)
{
	for (int n = 0; !__atomic_load_n(&shared->stop, __ATOMIC_RELAXED); n++) {
		int fd = memfd_create("resto", 0), status;
		pid_t child = fork();
		char path[64];

		if (!child) {
			unsigned char *a = mmap(NULL, 8 * MB, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0), *b;

			enter("curto");
			if (ftruncate(fd, 4 * MB))
				_exit(3);
			b = mmap(NULL, 4 * MB, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
			for (unsigned long i = 0; i < 8 * MB / PAGE; i++)
				fill((uint64_t *)(a + i * PAGE), 90, i, n);
			for (unsigned long i = 0; i < 4 * MB / PAGE; i++)
				fill((uint64_t *)(b + i * PAGE), 91, i, n);
			madvise(a, 8 * MB, MADV_PAGEOUT);
			_exit(0);
		}
		if (child < 0 || fd < 0)
			break;
		waitpid(child, &status, 0);
		snprintf(path, sizeof(path), CG "curto");
		for (int tries = 0; rmdir(path) && tries < 100; tries++)
			usleep(1000);
		/* As páginas do memfd passaram para o cgroup pai. O conteúdo tem que ser o mesmo. */
		unsigned char *b = mmap(NULL, 4 * MB, PROT_READ, MAP_SHARED, fd, 0);

		for (unsigned long i = 0; b != MAP_FAILED && i < 4 * MB / PAGE; i++)
			if (!intact((uint64_t *)(b + i * PAGE), 91, i, n))
				report_bad("cgroup-morto", 91, i, n);
		munmap(b, 4 * MB);
		close(fd);
		__atomic_fetch_add(&shared->apps, 1, __ATOMIC_RELAXED);
	}
	_exit(0);
}

static void integrity(long visits)
{
	enum { HOGS = 6 };
	unsigned long total = 0, each;
	long before[NCOUNTERS], after[NCOUNTERS], start = now();
	pid_t pids[HOGS], extra;
	int bad_exit = 0, status, toggled = 0;

	sscanf(strstr(get("/proc/meminfo"), "MemAvailable:"), "MemAvailable: %lu", &total);
	each = total / 4 * 5 / 4 / HOGS; /* 125% do que há livre, em páginas por processo */
	counters(before);
	for (int i = 0; i < HOGS; i++) {
		pids[i] = fork();
		if (!pids[i]) {
			int fd = -1;

			if (i == 0 && ((fd = memfd_create("grande", 0)) < 0 || ftruncate(fd, each * PAGE)))
				_exit(3);
			hog(i + 1, each, visits, fd);
		}
	}
	extra = fork();
	if (!extra)
		churn();
	/* O MGLRU sai e volta com as listas cheias. */
	while (__atomic_load_n(&shared->visits, __ATOMIC_RELAXED) < visits * HOGS / 3 && waitpid(pids[HOGS - 1], &status, WNOHANG) == 0)
		usleep(20000);
	toggled = !put("/sys/kernel/mm/lru_gen/enabled", "0");
	usleep(200000);
	toggled = toggled && !put("/sys/kernel/mm/lru_gen/enabled", "7");
	for (int i = 0; i < HOGS; i++) {
		if (waitpid(pids[i], &status, 0) == pids[i] && status)
			bad_exit++;
	}
	__atomic_store_n(&shared->stop, 1, __ATOMIC_RELAXED);
	waitpid(extra, &status, 0);
	counters(after);
	for (unsigned int i = 0; i < NCOUNTERS; i++)
		after[i] -= before[i];
	CHECK("paginas-intactas", !shared->bad, "%ld visitas em %lu MB para %lu MB livres, %ld páginas ruins", shared->visits, each * HOGS * PAGE / MB, total / 1024, shared->bad);
	CHECK("ninguem-morreu", !bad_exit && !counter(after, "oom_kill"), "%d processos com erro, %ld mortos por falta de memória", bad_exit, counter(after, "oom_kill"));
	CHECK("houve-pressao", counter(after, "pswpout") > (long)each && counter(after, "pswpin") > 1000, "%ld páginas saíram e %ld voltaram, %ld refaults", counter(after, "pswpout"),
	      counter(after, "pswpin"), counter(after, "workingset_refault_anon"));
	CHECK("caminhos-exercitados", shared->forks >= 5 && shared->moves >= 5 && shared->apps >= 3, "%ld forks, %ld mudanças de endereço, %ld cgroups que morreram", shared->forks, shared->moves,
	      shared->apps);
	CHECK("mglru-desliga-e-volta", toggled, "enabled=%s", get("/sys/kernel/mm/lru_gen/enabled"));
	say("NOTA", "duracao", "%ld ms", (now() - start) / 1000000);
}

/* ---- custo ---- */

static unsigned char *area_of(unsigned long pages, int owner)
{
	unsigned char *a = mmap(NULL, pages * PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);

	if (a == MAP_FAILED)
		return NULL;
	madvise(a, pages * PAGE, MADV_NOHUGEPAGE);
	for (unsigned long i = 0; i < pages; i++)
		fill((uint64_t *)(a + i * PAGE), owner, i, 0);
	return a;
}

/* Página por página e em ordem que não é a do endereço, como um app que volta. */
static unsigned long hop(unsigned long i, unsigned long pages)
{
	return i * 2654435761UL % pages;
}

static long best(long a, long b)
{
	return !a || b < a ? b : a;
}

static void cost(void)
{
	unsigned long pages = 32 * MB / PAGE, bad = 0;
	unsigned char *a = area_of(pages, 50);
	long out = 0, in = 0;
	volatile unsigned char sink;

	for (int round = 0; a && round < 3; round++) {
		long t = now();

		madvise(a, pages * PAGE, MADV_PAGEOUT);
		out = best(out, now() - t);
		t = now();
		for (unsigned long i = 0; i < pages; i++)
			sink = a[hop(i, pages) * PAGE];
		in = best(in, now() - t);
		for (unsigned long i = 0; i < pages; i++) {
			if (!intact((uint64_t *)(a + i * PAGE), 50, i, round))
				bad++;
			fill((uint64_t *)(a + i * PAGE), 50, i, round + 1);
		}
	}
	(void)sink;
	CHECK("custo-paginas-intactas", a && !bad, "%lu ruins", bad);
	MEDE("sair-para-a-zram", "instruções por página", (double)out / pages);
	MEDE("voltar-da-zram", "instruções por página", (double)in / pages);
	munmap(a, pages * PAGE);

	/* Alocar além do que existe: aqui entram a varredura, a idade e a escolha do MGLRU. */
	unsigned long total = 0, fit;
	long before[NCOUNTERS], after[NCOUNTERS], t;

	sscanf(strstr(get("/proc/meminfo"), "MemAvailable:"), "MemAvailable: %lu", &total);
	fit = total / 4;
	a = mmap(NULL, fit * 5 / 4 * PAGE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	madvise(a, fit * 5 / 4 * PAGE, MADV_NOHUGEPAGE);
	for (unsigned long i = 0; i < fit; i++)
		fill((uint64_t *)(a + i * PAGE), 51, i, 0);
	counters(before);
	t = now();
	for (unsigned long i = fit; i < fit * 5 / 4; i++)
		memset(a + i * PAGE, i, PAGE);
	t = now() - t;
	counters(after);
	MEDE("alocar-sob-pressao", "instruções por página", (double)t / (fit / 4));
	MEDE("varridas-por-recuperada", "páginas", (double)(counter(after, "pgscan_kswapd") + counter(after, "pgscan_direct") - counter(before, "pgscan_kswapd") - counter(before, "pgscan_direct")) /
	     (counter(after, "pgsteal_kswapd") + counter(after, "pgsteal_direct") - counter(before, "pgsteal_kswapd") - counter(before, "pgsteal_direct") + 1));
}

/* ---- inversão de prioridade ---- */

static int stopping;

static void *compressor(void *arg)
{
	unsigned long pages = 4 * MB / PAGE;
	unsigned char *a = area_of(pages, 60 + (long)arg);

	setpriority(PRIO_PROCESS, syscall(SYS_gettid), 10);
	while (!__atomic_load_n(&stopping, __ATOMIC_RELAXED)) {
		madvise(a, pages * PAGE, MADV_PAGEOUT);
		for (unsigned long i = 0; i < pages; i++)
			a[i * PAGE]++;
	}
	return NULL;
}

static int by_value(const void *a, const void *b)
{
	long x = *(const long *)a, y = *(const long *)b;

	return x < y ? -1 : x > y;
}

static void spread(const char *what, long *took, int count)
{
	static const struct { const char *name; int part; } CUTS[] = { { "p50", 500 }, { "p95", 950 }, { "p99", 990 }, { "pior", 999 } };
	char name[48];

	qsort(took, count, sizeof(*took), by_value);
	for (int i = 0; i < 4; i++) {
		snprintf(name, sizeof(name), "%s-%s", what, CUTS[i].name);
		MEDE(name, "µs", took[i == 3 ? count - 1 : count * CUTS[i].part / 1000] / 1000.0);
	}
}

static void inversion(void)
{
	enum { BATCH = 16, FRAMES = 400, WRITERS = 4 };
	static long woke[FRAMES], took[FRAMES];
	unsigned long pages = BATCH * FRAMES;
	unsigned char *a = area_of(pages, 70);
	pthread_t threads[WRITERS];
	volatile unsigned char sink;
	long next;

	/* Um quadro do app: a thread de desenho acorda e toca 16 páginas que estão na zram. */
	madvise(a, pages * PAGE, MADV_PAGEOUT);
	setpriority(PRIO_PROCESS, 0, -10);
	for (long i = 0; i < WRITERS; i++)
		pthread_create(&threads[i], NULL, compressor, (void *)i);
	next = now() + 50000000;
	for (int f = 0; f < FRAMES; f++, next += 8333333) {
		long begin;

		until(next);
		begin = now();
		woke[f] = begin - next; /* espera do escalonador, que a zram não muda */
		for (int i = 0; i < BATCH; i++)
			sink = a[hop(f * BATCH + i, pages) * PAGE];
		took[f] = now() - begin; /* aqui entra a espera por quem está comprimindo */
	}
	(void)sink;
	__atomic_store_n(&stopping, 1, __ATOMIC_RELAXED);
	for (int i = 0; i < WRITERS; i++)
		pthread_join(threads[i], NULL);
	spread("leitor-acordar", woke, FRAMES);
	spread("leitor-16-paginas", took, FRAMES);
}

/* ---- refault ---- */

enum { APPS = 8, SWITCHES = 60 };

/* Lê um arquivo como um app lê: metade por read e metade por mapeamento, e confere o conteúdo. */
static unsigned long read_file(const char *path, uint64_t owner, unsigned long skip, uint64_t *rng, int share)
{
	static uint64_t page[PAGE / 8];
	int fd = open(path, O_RDONLY | O_CLOEXEC);
	unsigned long bad = 0, pages;
	unsigned char *map;
	struct stat st;

	if (fd < 0 || fstat(fd, &st))
		return 1;
	posix_fadvise(fd, 0, 0, POSIX_FADV_RANDOM); /* sem leitura antecipada, cada releitura conta uma vez */
	pages = st.st_size / PAGE;
	map = mmap(NULL, st.st_size, PROT_READ, MAP_SHARED, fd, 0);
	for (unsigned long i = skip; i < pages; i++) {
		if (share < 100 && (int)(draw(rng) % 100) >= share)
			continue;
		if (i & 1) {
			bad += pread(fd, page, PAGE, i * PAGE) != (ssize_t)PAGE || page[0] != mix(owner << 32 | i);
		} else {
			bad += *(uint64_t *)(map + i * PAGE) != mix(owner << 32 | i);
		}
	}
	munmap(map, st.st_size);
	close(fd);
	return bad;
}

static void refault(int seed)
{
	static const char *const REPORT[] = { "pgmajfault", "pswpin", "pswpout", "workingset_refault_anon", "workingset_refault_file" };
	unsigned char *anon[APPS];
	unsigned long total = 0, pages, bad = 0;
	long before[NCOUNTERS], after[NCOUNTERS];
	uint64_t rng = seed * 1000003 + 17;
	char path[64], name[64];

	if (mount("/dev/vda", "/disco", "erofs", MS_RDONLY, NULL)) {
		CHECK("disco", 0, "mount: %s", strerror(errno));
		return;
	}
	sscanf(strstr(get("/proc/meminfo"), "MemAvailable:"), "MemAvailable: %lu", &total);
	pages = total / 4 / APPS; /* só o heap já ocupa o que há livre; os arquivos disputam com ele */
	for (int i = 0; i < APPS; i++)
		anon[i] = area_of(pages, 100 + i);
	/* As primeiras voltas enchem a memória e não contam. */
	for (int s = -APPS; s < SWITCHES; s++) {
		/* Alguns apps voltam muito mais do que os outros. */
		int app = s < 0 ? s + APPS : (int)(draw(&rng) % (1 + draw(&rng) % APPS));

		if (s == 0)
			counters(before);
		for (unsigned long i = 0; i < pages; i++) {
			/* 30% do heap em toda volta, 40% em metade delas, e 30% quase nunca. */
			unsigned int kind = i % 10, roll = draw(&rng) % 100;

			if (kind < 3 || (kind < 7 && roll < 50) || roll < 3)
				if (!intact((uint64_t *)(anon[app] + i * PAGE), 100 + app, i, 0))
					bad++;
		}
		snprintf(path, sizeof(path), "/disco/app%d", app);
		bad += read_file(path, app, 0, &rng, 70);
		/* Mídia: passa uma vez e não volta. */
		snprintf(path, sizeof(path), "/disco/midia%d", (s + APPS) % 24);
		bad += read_file(path, 50 + (s + APPS) % 24, 0, &rng, 100);
	}
	counters(after);
	CHECK("refault-paginas-intactas", !bad, "%lu ruins", bad);
	for (unsigned int i = 0; i < sizeof(REPORT) / sizeof(REPORT[0]); i++) {
		snprintf(name, sizeof(name), "%s-%d", REPORT[i], seed);
		MEDE(name, "por troca de app", (double)(counter(after, REPORT[i]) - counter(before, REPORT[i])) / SWITCHES);
	}
	snprintf(name, sizeof(name), "varridas-%d", seed);
	MEDE(name, "por troca de app", (double)(counter(after, "pgscan_kswapd") + counter(after, "pgscan_direct") - counter(before, "pgscan_kswapd") - counter(before, "pgscan_direct")) / SWITCHES);
}

static void probe(void)
{
	static char *const RUNS[][10] = {
		{ "/sonda", "latency", "--cpu", "1", "--sizes", "16,1024", "--pages", "thp", NULL },
		{ "/sonda", "bandwidth", "--cpus", "0,1,2,3", "--sizes", "64,1024", "--repeat", "2", NULL },
		{ "/sonda", "bandwidth", "--cpus", "2", "--sizes", "64", "--corrupt", "1", NULL },
	};
	static const int WANT[] = { 0, 0, 4 };

	for (int i = 0; i < 3; i++) {
		char name[32];
		int status = -1;
		pid_t child = fork();

		if (!child) {
			execv(RUNS[i][0], RUNS[i]);
			_exit(127);
		}
		waitpid(child, &status, 0);
		snprintf(name, sizeof(name), "sonda-%d", i + 1);
		CHECK(name, WIFEXITED(status) && WEXITSTATUS(status) == WANT[i], "código %d, esperado %d", WEXITSTATUS(status), WANT[i]);
	}
}

/* ---- preparo ---- */

static int swap_header(const char *dev, unsigned long bytes)
{
	unsigned char *page = calloc(1, PAGE);
	uint32_t *info = (uint32_t *)(page + 1024);
	int fd = open(dev, O_RDWR | O_CLOEXEC), rc;

	info[0] = 1;
	info[1] = bytes / PAGE - 1;
	memcpy(page + PAGE - 10, "SWAPSPACE2", 10);
	rc = fd < 0 || pwrite(fd, page, PAGE, 0) != (ssize_t)PAGE;
	close(fd);
	free(page);
	return rc;
}

static void setup(void)
{
	unsigned long total = 0;
	char size[32];
	int rc;

	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
	mount("cgroup2", "/sys/fs/cgroup", "cgroup2", 0, NULL);
	put(CG "cgroup.subtree_control", "+memory");
	sscanf(get("/proc/meminfo"), "MemTotal: %lu", &total);
	/* Como no aparelho: LZ4, metade da RAM, uma página por vez. */
	rc = put("/sys/block/zram0/comp_algorithm", "lz4");
	snprintf(size, sizeof(size), "%luK", total / 2);
	rc = rc ? rc : put("/sys/block/zram0/disksize", size);
	rc = rc ? rc : swap_header("/dev/zram0", total / 2 * 1024 / PAGE * PAGE);
	if (!rc && swapon("/dev/zram0", 0))
		rc = -errno;
	put("/proc/sys/vm/page-cluster", "0");
	CHECK("zram", !rc && strstr(get("/sys/block/zram0/comp_algorithm"), "[lz4]"), "rc=%d, %s para %lu MB de RAM", rc, size, total / 1024);
	CHECK("mglru", strtoul(get("/sys/kernel/mm/lru_gen/enabled"), NULL, 16) & 1, "%s", get("/sys/kernel/mm/lru_gen/enabled"));
}

int main(void)
{
	char *cmdline, part[32] = "integridade", *at;
	long value = 0;

	setvbuf(stdout, NULL, _IOLBF, 0);
	setup();
	shared = mmap(NULL, sizeof(*shared), PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANONYMOUS, -1, 0);
	cmdline = strdup(get("/proc/cmdline"));
	at = strstr(cmdline, "r8qmem.parte=");
	if (at)
		sscanf(at, "r8qmem.parte=%31[a-z]", part);
	at = strstr(cmdline, "r8qmem.valor=");
	if (at)
		value = atol(at + 13);
	if (!strcmp(part, "integridade"))
		integrity(value ? value : 20000);
	else if (!strcmp(part, "custo"))
		cost();
	else if (!strcmp(part, "inversao"))
		inversion();
	else if (!strcmp(part, "refault"))
		refault(value);
	else if (!strcmp(part, "sonda"))
		probe();
	say("NOTA", "mm_stat", "%s", get("/sys/block/zram0/mm_stat"));
	CHECK("fim", 1, "%s", part);
	sync();
	reboot(RB_POWER_OFF);
	return 0;
}
