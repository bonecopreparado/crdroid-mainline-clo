// SPDX-License-Identifier: Apache-2.0
/*
 * PID 1 da VM com a CPU do SM8250. Confere políticas, capacidades, domínios e EAS,
 * e simula cargas para comparar escalonadores. Cada linha tem uma destas formas:
 *     TEST <nome> PASS|FAIL|SKIP <detalhe>
 *     MEDE <nome> <valor> <unidade>
 *
 * O QEMU roda com -icount: uma instrução vale 1 ns do relógio da VM. Isso torna a
 * política do escalonador repetível, sem o ruído do computador, e só isso. Cache,
 * memória, frequência real e consumo do aparelho ficam de fora.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <semaphore.h>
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
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

#define MS 1000000L
#define TRACE "/sys/kernel/tracing/"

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

/* Usada por várias threads ao mesmo tempo, por isso com um buffer próprio. */
static long number(const char *fmt, ...)
{
	char path[256], text[64] = "";
	va_list ap;
	ssize_t n;
	int fd;

	va_start(ap, fmt);
	vsnprintf(path, sizeof(path), fmt, ap);
	va_end(ap);
	fd = open(path, O_RDONLY | O_CLOEXEC);
	if (fd < 0)
		return -1;
	n = read(fd, text, sizeof(text) - 1);
	close(fd);
	return n > 0 ? atol(text) : -1;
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

/* Trabalho de tamanho fixo em instruções, não em tempo: preempção não o encurta. */
static void work(long ns)
{
	unsigned long n = ns / 2;

	if (n)
		__asm__ volatile("1: subs %0, %0, #1\n b.ne 1b" : "+r"(n) : : "cc");
}

/* O mesmo trabalho na velocidade que a CPU 7 teria com a frequência pedida agora. */
static void work_dvfs(long ns)
{
	static int fd = -1;
	char text[16];
	long chunk;

	if (fd < 0)
		fd = open("/sys/devices/system/cpu/cpufreq/policy7/scaling_cur_freq", O_RDONLY | O_CLOEXEC);
	for (; ns > 0; ns -= chunk) {
		ssize_t n = pread(fd, text, sizeof(text) - 1, 0);
		long freq = 0;

		text[n > 0 ? n : 0] = 0;
		freq = atol(text);
		chunk = ns < 100000 ? ns : 100000;
		work(freq > 0 ? chunk * 2841600 / freq : chunk);
	}
}

static void pin(int cpu)
{
	cpu_set_t set;

	CPU_ZERO(&set);
	if (cpu >= 0) {
		CPU_SET(cpu, &set);
	} else {
		for (cpu = 0; cpu < 8; cpu++)
			CPU_SET(cpu, &set);
	}
	sched_setaffinity(0, sizeof(set), &set);
}

static int by_value(const void *a, const void *b)
{
	long x = *(const long *)a, y = *(const long *)b;

	return (x > y) - (x < y);
}

/* ------------------------------------------------- políticas, domínios e EAS */

/*
 * Com as frequências novas o kernel refaz os domínios em uma thread dele. Ele libera o domínio antigo
 * antes de apagar os arquivos que apontam para ele, então ler no meio da troca é ler memória liberada.
 * É do v7.4, só existe com sched_verbose, e o KASAN pega. Espera os arquivos ficarem um segundo iguais.
 */
static void wait_domains(void)
{
	struct stat st;
	ino_t last = 0;
	int i, same = 0;

	for (i = 0; i < 300 && same < 5; i++) {
		usleep(200000);
		if (stat("/sys/kernel/debug/sched/domains/cpu0/domain0/name", &st))
			continue;
		same = st.st_ino == last ? same + 1 : 0;
		last = st.st_ino;
	}
}

static void check_platform(void)
{
	static const struct { int cpu; long max; const char *cpus; } want[] = {
		{ 0, 1804800, "0 1 2 3" }, { 4, 2419200, "4 5 6" }, { 7, 2841600, "7" },
	};
	static const long capacity[] = { 284, 284, 284, 284, 871, 871, 871, 1024 };
	char detail[512] = "", path[128];
	int i, ok = 1, off = 0;

	for (i = 0; i < 100 && access("/sys/devices/system/cpu/cpufreq/policy7", F_OK); i++)
		usleep(20000);
	for (i = 0; i < 3; i++) {
		long max = number("/sys/devices/system/cpu/cpufreq/policy%d/cpuinfo_max_freq", want[i].cpu);

		snprintf(path, sizeof(path), "/sys/devices/system/cpu/cpufreq/policy%d/related_cpus", want[i].cpu);
		ok &= max == want[i].max && !strncmp(get(path), want[i].cpus, strlen(want[i].cpus));
		snprintf(path, sizeof(path), "/sys/devices/system/cpu/cpufreq/policy%d/scaling_governor", want[i].cpu);
		ok &= !strcmp(get(path), "schedutil");
		off += snprintf(detail + off, sizeof(detail) - off, "policy%d até %ld kHz com %s; ", want[i].cpu, max, get(path));
	}
	CHECK("cpu-politicas", ok, "%s", detail);

	for (i = 0, ok = 1, off = 0; i < 8; i++) {
		long c = number("/sys/devices/system/cpu/cpu%d/cpu_capacity", i);

		ok &= labs(c - capacity[i]) <= 1;
		off += snprintf(detail + off, sizeof(detail) - off, "%ld ", c);
	}
	CHECK("cpu-capacidades", ok, "%s", detail);

	wait_domains();
	snprintf(detail, sizeof(detail), "%s", get("/sys/kernel/debug/sched/domains/cpu0/domain0/name"));
	ok = !strcmp(detail, "MC") && access("/sys/kernel/debug/sched/domains/cpu0/domain1", F_OK);
	CHECK("dominio-unico", ok, "cpu0: domain0=%s%s", detail,
	      access("/sys/kernel/debug/sched/domains/cpu0/domain1", F_OK) ? ", sem domain1" : ", com domain1");
	snprintf(detail, sizeof(detail), "%s", get("/sys/kernel/debug/sched/domains/cpu0/domain0/flags"));
	CHECK("dominio-assimetrico", strstr(detail, "SD_ASYM_CPUCAPACITY_FULL") != NULL, "%s", detail);
	ok = number("/proc/sys/kernel/sched_energy_aware") == 1 && !access("/sys/kernel/debug/energy_model", F_OK);
	CHECK("modelo-de-energia", ok, "sched_energy_aware=%ld", number("/proc/sys/kernel/sched_energy_aware"));
}

/* Grupos do balanceamento, como o kernel os escreveu no log com sched_verbose. */
static void check_groups(void)
{
	static char line[8192];
	int fd = open("/dev/kmsg", O_RDONLY | O_NONBLOCK), groups = 0, single = 0;
	ssize_t n;

	while (fd >= 0 && ((n = read(fd, line, sizeof(line) - 1)) > 0 || errno == EPIPE)) {
		char *p, *end;

		if (n <= 0)
			continue;
		line[n] = 0;
		if (!strstr(line, "groups:"))
			continue;
		for (p = line; (p = strstr(p, "span=")); p = end) {
			p += 5;
			end = p + strspn(p, "0123456789-,");
			groups++;
			if (end - p == 1)
				single++;
		}
	}
	if (fd >= 0)
		close(fd);
	CHECK("grupos-de-uma-cpu", groups && groups == single, "%d grupos, %d com uma CPU só", groups, single);
	MEDE("grupos-de-balanceamento", "grupos", groups);
}

/* ------------------------------------------------------------- traço do kernel */

static void trace_start(const char *const *events, int count)
{
	int i;
	char path[256];

	put(TRACE "tracing_on", "0");
	put(TRACE "trace_clock", "mono");
	put(TRACE "buffer_size_kb", "8192");
	put(TRACE "trace", "");
	for (i = 0; i < count; i++) {
		snprintf(path, sizeof(path), TRACE "events/%s/enable", events[i]);
		put(path, "1");
	}
	put(TRACE "tracing_on", "1");
}

static FILE *trace_stop(const char *const *events, int count)
{
	int i;
	char path[256];

	put(TRACE "tracing_on", "0");
	for (i = 0; i < count; i++) {
		snprintf(path, sizeof(path), TRACE "events/%s/enable", events[i]);
		put(path, "0");
	}
	return fopen(TRACE "trace", "r");
}

/* "  nome-123  [007] d..2.  1.234567: evento: resto" */
static int trace_line(char *line, double *t, int *cpu, char **event)
{
	char *b = strchr(line, '['), *c;

	if (line[0] == '#' || !b || sscanf(b, "[%d]", cpu) != 1)
		return 0;
	c = strstr(b, ": ");
	if (!c)
		return 0;
	*event = c + 2;
	while (c > b && c[-1] != ' ')
		c--;
	*t = atof(c);
	return 1;
}

static volatile int stop;
static pthread_barrier_t gate;

struct hog { int cpu, nice; const char *group; volatile long done; pthread_t id; };

/* Entra em um grupo de CPU como os do Android. Sem nome, a thread fica onde está. */
static void join_group(const char *name)
{
	char path[64];

	if (!name)
		return;
	snprintf(path, sizeof(path), "/dev/cpuctl/%s/tasks", name);
	put(path, "0");
}

static void *hog_main(void *arg)
{
	struct hog *h = arg;

	pin(h->cpu);
	join_group(h->group);
	setpriority(PRIO_PROCESS, syscall(SYS_gettid), h->nice);
	pthread_barrier_wait(&gate);
	while (!stop) {
		work(50000);
		h->done += 50000;
	}
	return NULL;
}

/*
 * Uma tarefa acorda no núcleo Prime parado e fica ocupada. Quanto tempo até o driver receber a
 * frequência máxima, quanto trabalho se perde no caminho, e quando a DDR recebe o voto dela?
 * O tick cai em um ponto diferente a cada vez, então são oito subidas e vale a mediana.
 */
struct ramp { double from, first, top, lost, ddr; int changes; };

static struct ramp one_ramp(int round)
{
	static const char *const events[] = { "power/cpu_frequency" };
	const double max = 2841600, ddr_max = 8368000;
	struct hog h = { .cpu = 7 };
	struct ramp r = { 0 };
	double start = 0, last = 0, freq, t;
	char line[512], *event;
	FILE *f;
	int cpu;

	pin(0);
	usleep(400000 + round * 1700);
	trace_start(events, 1);
	stop = 0;
	pthread_barrier_init(&gate, NULL, 2);
	pthread_create(&h.id, NULL, hog_main, &h);
	usleep(20000 + round * 410);
	/* A CPU parada fica na última frequência pedida, que nem sempre é a menor. */
	freq = r.from = number("/sys/devices/system/cpu/cpufreq/policy7/scaling_cur_freq");
	put(TRACE "trace_marker", "inicio\n");
	pthread_barrier_wait(&gate);
	usleep(250000);
	put(TRACE "trace_marker", "final\n");
	stop = 1;
	pthread_join(h.id, NULL);
	f = trace_stop(events, 1);
	while (f && fgets(line, sizeof(line), f)) {
		long state;
		int id;

		if (!trace_line(line, &t, &cpu, &event))
			continue;
		if (strstr(event, "inicio"))
			start = last = t;
		if (!start)
			continue;
		if (strstr(event, "final"))
			break;
		if (sscanf(event, "cpu_frequency: state=%ld cpu_id=%d", &state, &id) == 2 && id == 7) {
			r.lost += (t - last) * (1 - freq / max) * 1e3;
			last = t;
			freq = state;
			r.changes++;
			if (!r.first)
				r.first = (t - start) * 1e3;
			if (!r.top && state >= max)
				r.top = (t - start) * 1e3;
		}
		if (!r.ddr && strstr(event, "ddr ") && atol(strstr(event, "ddr ") + 4) >= ddr_max)
			r.ddr = (t - start) * 1e3;
	}
	if (f)
		fclose(f);
	return r;
}

static int by_double(const void *a, const void *b)
{
	double x = *(const double *)a, y = *(const double *)b;

	return x < y ? -1 : x > y;
}

static void measure_ramp(const char *suffix)
{
	enum { RAMPS = 8 };
	double first[RAMPS], top[RAMPS], lost[RAMPS], ddr[RAMPS], from[RAMPS];
	char name[96];
	int i, good = 0;

	for (i = 0; i < RAMPS; i++) {
		struct ramp r = one_ramp(i);

		good += r.top > 0 && r.ddr > 0;
		first[i] = r.first;
		top[i] = r.top;
		lost[i] = r.lost;
		ddr[i] = (r.ddr - r.top) * 1e3;
		from[i] = r.from / 1e3;
		say("NOTA", "subida", "%d de %.0f MHz: %.1f ms até mudar, %.1f até o topo, %d mudanças", i, from[i], first[i], top[i], r.changes);
	}
	snprintf(name, sizeof(name), "frequencia-chega-ao-teto%s", suffix);
	CHECK(name, good == RAMPS, "%d de %d subidas", good, RAMPS);
#define RAMP(field, unit, values) (qsort(values, RAMPS, sizeof(*values), by_double), snprintf(name, sizeof(name), "subida-" field "%s", suffix), \
				   MEDE(name, unit, (values[RAMPS / 2 - 1] + values[RAMPS / 2]) / 2))
	RAMP("frequencia-inicial", "MHz", from);
	RAMP("primeira-mudanca", "ms", first);
	RAMP("ate-o-teto", "ms", top);
	RAMP("trabalho-perdido", "ms na frequência máxima", lost);
	RAMP("voto-da-ddr", "us depois do teto", ddr);
}

/* Uma tarefa que ocupa parte de cada quadro: que frequência ela recebe, em média, enquanto roda? */
static double periodic_frequency(long busy, long period)
{
	long t = now() + period, sum = 0, count = 0, end = now() + 1500 * MS, skip = now() + 500 * MS;

	pin(7);
	while (now() < end) {
		long left;

		until(t);
		t += period;
		for (left = busy; left > 0; left -= 100000) {
			work_dvfs(100000);
			if (now() > skip) {
				sum += number("/sys/devices/system/cpu/cpufreq/policy7/scaling_cur_freq") / 1000;
				count++;
			}
		}
	}
	return count ? (double)sum / count : -1;
}

/* ------------------------------------------------------------- cargas simuladas */

struct scene {
	const char *name;
	long period, ui, render;
	int ui_nice, frames;
	int jobs;		/* threads que recebem um trabalho curto por quadro */
	long job;
	int dvfs, spike;	/* trabalho na velocidade da frequência; a cada spike quadros, um 60% maior */
	struct { int count, nice; } hogs[2];
	const char *front, *back;	/* grupo de CPU de quem desenha e de quem ocupa */
};

static struct scene scene;
static sem_t to_render, to_job, frame_done;
static long vsync, *latency;
static int scene_cpu, dropped, scene_floor;
static volatile int heavy;

/* O piso que o Power HAL pede para as threads do app da frente, de 0 a 1024. */
static void take_floor(void);

static void scene_work(long ns)
{
	if (heavy)
		ns += ns * 6 / 10;
	if (scene.dvfs)
		work_dvfs(ns);
	else
		work(ns);
}

static void *render_main(void *arg)
{
	int n;

	pin(scene_cpu);
	join_group(scene.front);
	setpriority(PRIO_PROCESS, syscall(SYS_gettid), scene.ui_nice);
	take_floor();
	pthread_barrier_wait(&gate);
	for (n = 0; n < scene.frames; n++) {
		sem_wait(&to_render);
		scene_work(scene.render);
		latency[n] = now() - vsync;
		sem_post(&frame_done);
	}
	return arg;
}

static void *job_main(void *arg)
{
	pin(scene_cpu);
	join_group(scene.front);
	setpriority(PRIO_PROCESS, syscall(SYS_gettid), scene.ui_nice);
	take_floor();
	pthread_barrier_wait(&gate);
	for (;;) {
		sem_wait(&to_job);
		if (stop)
			return arg;
		scene_work(scene.job);
	}
}

static void *ui_main(void *arg)
{
	long t;
	int n, i;

	pin(scene_cpu);
	join_group(scene.front);
	setpriority(PRIO_PROCESS, syscall(SYS_gettid), scene.ui_nice);
	take_floor();
	pthread_barrier_wait(&gate);
	t = now() + scene.period;
	for (n = 0; n < scene.frames; n++) {
		until(t);
		vsync = t;
		heavy = scene.spike && n % scene.spike == scene.spike - 1;
		for (i = 0; i < scene.jobs; i++)
			sem_post(&to_job);
		scene_work(scene.ui);
		sem_post(&to_render);
		sem_wait(&frame_done);
		/* O próximo quadro começa no próximo vsync que ainda não passou. */
		for (t += scene.period; t < now(); t += scene.period)
			dropped++;
	}
	return arg;
}

/* Uma rodada: devolve as latências em all[] e a fatia da CPU que sobrou para o fundo. */
static double scene_round(int cpu, long *all)
{
	struct hog hogs[8] = { 0 };
	pthread_t ui, render, job[8];
	long begin, end, cpu_ns = 0;
	int i, k, n = 0;

	scene_cpu = cpu;
	stop = heavy = 0;
	latency = all;
	sem_init(&to_render, 0, 0);
	sem_init(&to_job, 0, 0);
	sem_init(&frame_done, 0, 0);
	for (k = 0; k < 2; k++)
		for (i = 0; i < scene.hogs[k].count; i++, n++)
			hogs[n] = (struct hog){ .cpu = cpu, .nice = scene.hogs[k].nice, .group = scene.back };
	pthread_barrier_init(&gate, NULL, 3 + n + scene.jobs);
	for (i = 0; i < n; i++)
		pthread_create(&hogs[i].id, NULL, hog_main, &hogs[i]);
	for (i = 0; i < scene.jobs; i++)
		pthread_create(&job[i], NULL, job_main, NULL);
	pthread_create(&render, NULL, render_main, NULL);
	pthread_create(&ui, NULL, ui_main, NULL);
	pthread_barrier_wait(&gate);
	begin = now();
	pthread_join(ui, NULL);
	pthread_join(render, NULL);
	end = now();
	for (i = 0; i < n; i++)
		cpu_ns += hogs[i].done;
	stop = 1;
	for (i = 0; i < scene.jobs; i++)
		sem_post(&to_job);
	for (i = 0; i < n; i++)
		pthread_join(hogs[i].id, NULL);
	for (i = 0; i < scene.jobs; i++)
		pthread_join(job[i], NULL);
	return 100.0 * cpu_ns / (end - begin);
}

/*
 * A frequência e o vsync podem entrar em ritmos diferentes conforme a fase em que a carga começa.
 * Por isso cada cena se repete com pausas de tamanhos diferentes antes, e a faixa entra no resultado.
 */
static int rounds = 6;	/* r8qvm.rodadas= */

static void run_scene(const struct scene *s, int cpu, const char *suffix)
{
	const int ROUNDS = rounds;
	long *all = calloc(ROUNDS * s->frames, sizeof(*all));
	int i, r, total = ROUNDS * s->frames, late = 0, best = s->frames, worst = 0;
	double background = 0;
	char name[96];

	scene = *s;
	dropped = 0;
	for (r = 0; r < ROUNDS; r++) {
		int mine = 0;

		usleep(60000 + r * 2700);
		background += scene_round(cpu, all + r * s->frames) / ROUNDS;
		for (i = 0; i < s->frames; i++)
			mine += all[r * s->frames + i] > s->period;
		late += mine;
		best = mine < best ? mine : best;
		worst = mine > worst ? mine : worst;
	}
	qsort(all, total, sizeof(*all), by_value);
#define OUT(field, unit, value) (snprintf(name, sizeof(name), "%s-%s%s", s->name, field, suffix), MEDE(name, unit, value))
	OUT("quadro-p50", "ms", all[total / 2] / 1e6);
	OUT("quadro-p99", "ms", all[total * 99 / 100] / 1e6);
	OUT("quadro-pior", "ms", all[total - 1] / 1e6);
	OUT("quadros-atrasados", "%", 100.0 * late / total);
	OUT("melhor-rodada", "% de atrasados", 100.0 * best / s->frames);
	OUT("pior-rodada", "% de atrasados", 100.0 * worst / s->frames);
	OUT("quadros-pulados", "quadros", dropped);
	if (s->hogs[0].count)
		OUT("fundo", "% da CPU", background);
	free(all);
}

static long switches(pthread_t id, int tid)
{
	char path[64], *p;

	(void)id;
	snprintf(path, sizeof(path), "/proc/self/task/%d/status", tid);
	p = strstr(get(path), "nonvoluntary_ctxt_switches:");
	return p ? atol(p + 27) : -1;
}

static int pair_tid[2];

static void *pair_main(void *arg)
{
	long i = (long)arg;

	pin(7);
	pair_tid[i] = syscall(SYS_gettid);
	pthread_barrier_wait(&gate);
	while (!stop)
		work(20000);
	return NULL;
}

/* Duas tarefas iguais disputam uma CPU: de quanto em quanto tempo elas se revezam? */
static void measure_slice(void)
{
	pthread_t id[2];
	long i, begin, n;

	stop = 0;
	pthread_barrier_init(&gate, NULL, 3);
	for (i = 0; i < 2; i++)
		pthread_create(&id[i], NULL, pair_main, (void *)i);
	pthread_barrier_wait(&gate);
	usleep(200000);
	n = switches(id[0], pair_tid[0]) + switches(id[1], pair_tid[1]);
	begin = now();
	usleep(1000000);
	n = switches(id[0], pair_tid[0]) + switches(id[1], pair_tid[1]) - n;
	begin = now() - begin;
	stop = 1;
	for (i = 0; i < 2; i++)
		pthread_join(id[i], NULL);
	MEDE("fatia-medida", "ms", n ? begin / 1e6 / n : 0);
	MEDE("fatia-configurada", "ms", number("/sys/kernel/debug/sched/base_slice_ns") / 1e6);
	if (!access("/proc/sys/kernel/sched_bore", R_OK))
		MEDE("sched_bore", "chave", number("/proc/sys/kernel/sched_bore"));
}

static void *waker_main(void *arg)
{
	pin(7);
	pthread_barrier_wait(&gate);
	while (!stop) {
		work(500000);
		usleep(1000);
	}
	return arg;
}

/* Uma tarefa longa contra quatro que acordam o tempo todo: ela ainda anda? */
static void measure_starvation(void)
{
	struct hog h = { .cpu = 7 };
	pthread_t id[4];
	long begin;
	int i;

	stop = 0;
	pthread_barrier_init(&gate, NULL, 6);
	pthread_create(&h.id, NULL, hog_main, &h);
	for (i = 0; i < 4; i++)
		pthread_create(&id[i], NULL, waker_main, NULL);
	pthread_barrier_wait(&gate);
	usleep(500000);
	h.done = 0;
	begin = now();
	usleep(2000000);
	begin = now() - begin;
	stop = 1;
	pthread_join(h.id, NULL);
	for (i = 0; i < 4; i++)
		pthread_join(id[i], NULL);
	CHECK("tarefa-longa-anda", h.done * 100 > begin * 2, "%.1f%% da CPU contra quatro tarefas curtas", 100.0 * h.done / begin);
	MEDE("tarefa-longa", "% da CPU", 100.0 * h.done / begin);
}

/* ---------------------------------------------------------- parâmetros de tarefas */

struct attr {
	uint32_t size, policy;
	uint64_t flags;
	int32_t nice;
	uint32_t priority;
	uint64_t runtime, deadline, period;
	uint32_t util_min, util_max;
};

static struct attr attr_get(void)
{
	struct attr a = { .size = sizeof(a) };

	syscall(SYS_sched_getattr, 0, &a, sizeof(a), 0);
	return a;
}

static int attr_set(struct attr *a)
{
	a->size = sizeof(*a);
	return syscall(SYS_sched_setattr, 0, a, 0);
}

static void take_floor(void)
{
	struct attr a = { .flags = 0x28 /* KEEP_PARAMS | UTIL_CLAMP_MIN */, .util_min = scene_floor };

	if (scene_floor)
		attr_set(&a);
}

static void check_params(void)
{
	struct sched_param zero = { 0 }, rt = { .sched_priority = 10 };
	struct attr a, def = attr_get();
	long i, begin, rounds = 20000;
	int ok;

	pin(7);
	begin = now();
	for (i = 0; i < rounds; i++)
		sched_setparam(0, &zero);
	MEDE("sched_setparam-repetido", "ns por chamada", (double)(now() - begin) / rounds);

	/* Fatia própria: continua depois de um setparam igual e volta ao padrão quando pedida. */
	a = (struct attr){ .runtime = 5 * MS };
	ok = !attr_set(&a);
	sched_setparam(0, &zero);
	a = attr_get();
	CHECK("fatia-propria-fica", ok && a.runtime == 5 * MS, "%llu ns", (unsigned long long)a.runtime);
	a = (struct attr){ .runtime = def.runtime ? def.runtime : 3 * MS };
	ok = !attr_set(&a);
	a = attr_get();
	CHECK("fatia-igual-ao-padrao", ok && a.runtime == (def.runtime ? def.runtime : 3 * MS), "%llu ns", (unsigned long long)a.runtime);
	a = (struct attr){ 0 };
	attr_set(&a);

	/* O piso pedido pela tarefa fica. O piso implícito de tempo real some ao voltar. */
	a = (struct attr){ .flags = 0x20 /* UTIL_CLAMP_MIN */, .util_min = 512 };
	ok = !attr_set(&a);
	sched_setparam(0, &zero);
	a = attr_get();
	CHECK("piso-pedido-fica", ok && a.util_min == 512, "uclamp_min=%u", a.util_min);
	a = (struct attr){ .flags = 0x20, .util_min = (uint32_t)-1 };
	attr_set(&a);
	sched_setscheduler(0, SCHED_FIFO, &rt);
	sched_setscheduler(0, SCHED_OTHER, &zero);
	sched_setparam(0, &zero);
	a = attr_get();
	CHECK("piso-de-tempo-real-some", a.policy == SCHED_OTHER && a.util_min == 0, "uclamp_min=%u", a.util_min);
}

/* ------------------------------------------------- colocação com o modelo de energia */

static long placed[8];
static long small_ns, warm_ns;

static void *small_main(void *arg)
{
	long t;

	pin(-1);
	pthread_barrier_wait(&gate);
	work(warm_ns);
	t = now();
	while (!stop) {
		work(small_ns);
		__atomic_fetch_add(&placed[sched_getcpu()], 1, __ATOMIC_RELAXED);
		t += 10 * MS;
		until(t > now() ? t : (t = now()));
	}
	return arg;
}

/*
 * Parte das vezes em que as tarefas rodam nos núcleos pequenos. Um núcleo pequeno da VM é tão rápido
 * quanto um grande, e a tarefa que começa nele nunca parece apertada. Por isso a pesada primeiro
 * ocupa a CPU sem pausa, e o escalonador tem que tirá-la de lá.
 */
static double little_share(long ns, int tasks, long warm)
{
	pthread_t id[8];
	long all = 0, little = 0;
	int i;

	memset(placed, 0, sizeof(placed));
	small_ns = ns;
	warm_ns = warm;
	stop = 0;
	pthread_barrier_init(&gate, NULL, tasks + 1);
	for (i = 0; i < tasks; i++)
		pthread_create(&id[i], NULL, small_main, NULL);
	pthread_barrier_wait(&gate);
	usleep(300000 + warm / 1000);
	memset(placed, 0, sizeof(placed));
	usleep(1000000);
	stop = 1;
	for (i = 0; i < tasks; i++)
		pthread_join(id[i], NULL);
	for (i = 0; i < 8; i++) {
		all += placed[i];
		little += i < 4 ? placed[i] : 0;
	}
	return all ? 100.0 * little / all : -1;
}

static void check_energy(void)
{
	double small = little_share(300000, 4, 0), large = little_share(6 * MS, 1, 300 * MS);

	CHECK("tarefa-leve-fica-nos-pequenos", small >= 90, "%.0f%% das vezes", small);
	CHECK("tarefa-pesada-sobe", large >= 0 && large <= 10, "%.0f%% das vezes nos pequenos", large);
}

/*
 * Um toque depois de meio segundo parado: 12 ms de trabalho na frequência máxima, como o primeiro
 * quadro de uma lista ou de um app. Em quanto tempo ele fica pronto?
 */
static void measure_touch(const char *suffix)
{
	enum { TOUCHES = 15 };
	long took[TOUCHES];
	char name[64];
	int i;

	pin(7);
	for (i = 0; i < TOUCHES; i++) {
		long begin;

		usleep(400000 + i * 1300);
		begin = now();
		work_dvfs(12 * MS);
		took[i] = now() - begin;
	}
	qsort(took, TOUCHES, sizeof(*took), by_value);
	snprintf(name, sizeof(name), "toque-depois-de-parado%s", suffix);
	MEDE(name, "ms para 12 ms de trabalho", took[TOUCHES / 2] / 1e6);
	snprintf(name, sizeof(name), "toque-pior%s", suffix);
	MEDE(name, "ms para 12 ms de trabalho", took[TOUCHES - 1] / 1e6);
}

/*
 * Rolagem a 120 Hz que começa com o aparelho parado. Aumenta o trabalho por quadro de meio em meio
 * milissegundo, na frequência máxima, e procura até onde pelo menos 95% dos quadros saem no prazo.
 */
static void measure_scroll(const char *suffix)
{
	enum { FRAMES = 40, ROUNDS = 2 };
	static long all[FRAMES];
	long total, best = 0;
	char name[64];
	int i, r;

	for (total = 5; total <= 16; total++) {
		int late = 0;

		scene = (struct scene){ .period = 8333333, .ui = total * MS / 2 * 2 / 5, .render = total * MS / 2 * 3 / 5,
					.ui_nice = -10, .frames = FRAMES, .dvfs = 1 };
		for (r = 0; r < ROUNDS; r++) {
			usleep(300000 + r * 3100 + total * 700);
			scene_round(7, all);
			for (i = 0; i < FRAMES; i++)
				late += all[i] > scene.period;
		}
		if (late * 20 <= FRAMES * ROUNDS)
			best = total;
		if (total == 8 || total == 10 || total == 12) {
			snprintf(name, sizeof(name), "rolagem-com-%ldms%s", total / 2, suffix);
			MEDE(name, "% de atrasados", 100.0 * late / (FRAMES * ROUNDS));
		}
	}
	snprintf(name, sizeof(name), "rolagem-maior-carga%s", suffix);
	MEDE(name, "ms por quadro na frequência máxima", best / 2.0);
}

/* Um ajuste por VM. O sufixo entra no nome de cada medida. */
static const struct { const char *name, *path, *value; int floor; } tunings[] = {
	{ "", NULL, NULL, 0 },
	{ "-pelt16", "/proc/sys/kernel/sched_pelt_multiplier", "2", 0 },
	{ "-pelt8", "/proc/sys/kernel/sched_pelt_multiplier", "4", 0 },
	{ "-rampa32", "/sys/devices/system/cpu/cpufreq/policy7/schedutil/rampup_us", "32000", 0 },
	{ "-rampa16", "/sys/devices/system/cpu/cpufreq/policy7/schedutil/rampup_us", "16000", 0 },
	{ "-rampa8", "/sys/devices/system/cpu/cpufreq/policy7/schedutil/rampup_us", "8000", 0 },
	{ "-piso30", NULL, NULL, 307 },
	{ "-piso60", NULL, NULL, 614 },
	{ "-rampa16-piso30", "/sys/devices/system/cpu/cpufreq/policy7/schedutil/rampup_us", "16000", 307 },
};

static void measure_frequency(const char *which)
{
	static const struct scene scenes[] = {
		/* Jogo a 60 Hz com metade da CPU ocupada e um quadro 60% mais pesado a cada dez. */
		{ .name = "jogo-dvfs", .period = 16666666, .ui = 4 * MS, .render = 3 * MS, .frames = 60, .jobs = 2, .job = 750000, .dvfs = 1, .spike = 10 },
	};
	const char *suffix = NULL;
	char name[64];
	int i, pid, slow = 0;

	for (i = 0; i < (int)(sizeof(tunings) / sizeof(*tunings)) && !suffix; i++)
		if (!strcmp(which, tunings[i].name))
			suffix = tunings[i--].name;
	if (!suffix || (tunings[i].path && access(tunings[i].path, W_OK)))
		return;
	if (tunings[i].path)
		CHECK("ajuste-aceito", !put(tunings[i].path, tunings[i].value) && !strcmp(get(tunings[i].path), tunings[i].value),
		      "%s = %s", tunings[i].path, get(tunings[i].path));
	if (strstr(which, "pelt"))
		CHECK("pelt-recusa-valor-errado", put(tunings[i].path, "3") == -EINVAL && !strcmp(get(tunings[i].path), tunings[i].value), "3");
	scene_floor = tunings[i].floor;
	take_floor();
	if (!*suffix) {
		for (pid = 1; pid < 400; pid++) {
			snprintf(name, sizeof(name), "/proc/%d/comm", pid);
			if (!strncmp(get(name), "sugov:", 6))
				slow++;
		}
		MEDE("threads-sugov", "threads", slow);
	}
	if (!scene_floor)
		measure_ramp(suffix);
	measure_touch(suffix);
	measure_scroll(suffix);
	run_scene(&scenes[0], 7, suffix);
	snprintf(name, sizeof(name), "carga-leve-a-60hz%s", suffix);
	MEDE(name, "MHz enquanto roda", periodic_frequency(4 * MS, 16666666));
	snprintf(name, sizeof(name), "carga-curta-a-250hz%s", suffix);
	MEDE(name, "MHz enquanto roda", periodic_frequency(800000, 4 * MS));
	pin(0);
	usleep(300000);
	if (!*suffix) {
		/* Tempo de CPU das threads que trocam a frequência ou votam a banda no lugar do escalonador. */
		long ns = 0, changes = 0;

		for (pid = 1; pid < 400; pid++) {
			char comm[64];

			snprintf(name, sizeof(name), "/proc/%d/comm", pid);
			snprintf(comm, sizeof(comm), "%s", get(name));
			if (!strncmp(comm, "sugov:", 6) || (!strncmp(comm, "kworker/", 8) && comm[strlen(comm) - 1] == 'H')) {
				char *run;

				snprintf(name, sizeof(name), "/proc/%d/sched", pid);
				run = strstr(get(name), "se.sum_exec_runtime");
				run = run ? strchr(run, ':') : NULL;
				ns += run ? atof(run + 1) * 1e6 : 0;
			}
		}
		for (i = 0; i < 8; i += i ? 3 : 4)
			changes += number("/sys/devices/system/cpu/cpufreq/policy%d/stats/total_trans", i);
		MEDE("trocas-de-frequencia", "trocas", changes);
		MEDE("threads-por-troca", "us de CPU", changes ? ns / 1e3 / changes : -1);
		MEDE("ddr-votos", "votos", number("/sys/module/fake_soc/parameters/ddr_votes"));
	}
	/* O run_cpu.py compara estes votos com os da tabela para as frequências em vigor. */
	say("BANDA", "voto", "%ld %ld %ld %ld %ld", number("/sys/module/fake_soc/parameters/dominio0"),
	    number("/sys/module/fake_soc/parameters/dominio1"), number("/sys/module/fake_soc/parameters/dominio2"),
	    number("/sys/module/fake_soc/parameters/ddr_peak"), number("/sys/module/fake_soc/parameters/l3"));
}

/* Doze tarefas em oito núcleos: o balanceamento passa por onde? Precisa do kernel instrumentado. */
static void measure_balance(void)
{
	static const char *const file = "/sys/kernel/debug/r8q_lb";
	struct hog hogs[12];
	int i;

	stop = 0;
	pthread_barrier_init(&gate, NULL, 13);
	for (i = 0; i < 12; i++) {
		hogs[i] = (struct hog){ .cpu = -1 };
		pthread_create(&hogs[i].id, NULL, hog_main, &hogs[i]);
	}
	pthread_barrier_wait(&gate);
	usleep(1500000);
	stop = 1;
	for (i = 0; i < 12; i++)
		pthread_join(hogs[i].id, NULL);
	if (!access(file, R_OK)) {
		char *p = strtok(get(file), "\n");

		for (; p; p = strtok(NULL, "\n"))
			say("MEDE", "balanceamento", "%s", p);
	}
}

#include "concorrencia.h"

int main(int argc, char **argv)
{
	static const struct scene scenes[] = {
		/* Interface a 120 Hz com as prioridades do Android, contra trabalho do próprio app e de fundo. */
		{ .name = "interface", .period = 8333333, .ui = 1500000, .render = 2500000, .ui_nice = -10, .frames = 60, .hogs = { { 2, 0 }, { 2, 10 } } },
		/* A mesma, sem prioridade: é o caso em que o BORE promete ajudar. */
		{ .name = "interface-sem-nice", .period = 8333333, .ui = 1500000, .render = 2500000, .frames = 60, .hogs = { { 2, 0 } } },
		/* Jogo a 60 Hz: a thread principal é a que roda por mais tempo. */
		{ .name = "jogo", .period = 16666666, .ui = 6 * MS, .render = 4 * MS, .frames = 40, .jobs = 3, .job = 1000000, .hogs = { { 1, 0 } } },
	};
	unsigned int i;
	char *part, which[32] = "";
	int fd;

	(void)argv;
	if (argc > 1)
		return child_main();
	mkdir("/proc", 0755);
	mkdir("/sys", 0755);
	mount("proc", "/proc", "proc", 0, NULL);
	mount("sysfs", "/sys", "sysfs", 0, NULL);
	mount("devtmpfs", "/dev", "devtmpfs", 0, NULL);
	mount("debugfs", "/sys/kernel/debug", "debugfs", 0, NULL);
	mount("tracefs", "/sys/kernel/tracing", "tracefs", 0, NULL);
	fd = open("/dev/console", O_RDWR);
	if (fd >= 0) {
		dup2(fd, 0);
		dup2(fd, 1);
		dup2(fd, 2);
	}
	printf("\n");
	fd = open("/mod/fake_soc.ko", O_RDONLY);
	CHECK("soc-de-mentira", fd >= 0 && !syscall(SYS_finit_module, fd, "", 0), "errno=%d", errno);
	/* Cada VM faz uma parte: a política, quem espera por quem, ou a frequência com um dos ajustes. */
	part = strstr(get("/proc/cmdline"), "r8qvm.parte=frequencia");
	if (part)
		snprintf(which, sizeof(which), "%.*s", (int)strcspn(part + 22, " \n"), part + 22);
	part = part ? which : NULL;
	if (strstr(get("/proc/cmdline"), "r8qvm.rodadas="))
		rounds = atoi(strstr(get("/proc/cmdline"), "r8qvm.rodadas=") + 14);
	check_platform();
	if (part) {
		measure_frequency(which);
	} else if (strstr(get("/proc/cmdline"), "r8qvm.parte=binder")) {
		check_binder();
		if (mount_groups())
			stress_mutex();
	} else if (strstr(get("/proc/cmdline"), "r8qvm.parte=mutex")) {
		measure_mutex();
		stress_mutex();
	} else if (strstr(get("/proc/cmdline"), "r8qvm.parte=concorrencia")) {
		measure_binder();
		check_futex();
		check_audio();
		measure_forks();
		measure_groups();
	} else {
		check_groups();
		check_params();
		measure_slice();
		measure_starvation();
		check_energy();
		for (i = 0; i < sizeof(scenes) / sizeof(*scenes); i++)
			run_scene(&scenes[i], 7, "");
		measure_balance();
	}
	CHECK("fim", 1, "chegou ao fim");
	sync();
	reboot(RB_POWER_OFF);
	return 0;
}
