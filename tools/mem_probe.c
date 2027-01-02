// SPDX-License-Identifier: Apache-2.0
/*
 * Sonda M1: latência e banda de cada nível da memória, com cada byte conferido.
 *
 *     aarch64-linux-gnu-gcc -O2 -static -Wall -o mem_probe tools/mem_probe.c -lpthread
 *     mem_probe latency --cpu 7 --sizes 16,64,256,1024,4096,65536 [--pages 4k|thp] [--repeat 5]
 *     mem_probe bandwidth --cpus 4,5,6,7 --sizes 65536 [--repeat 5]
 *
 * Usa só memória do próprio processo e não precisa de root. Tamanhos em KiB, sempre potência de dois.
 *
 * latency anda por uma lista encadeada em ordem sorteada, uma linha de cache por passo: nem a
 * leitura antecipada nem a execução fora de ordem escondem a espera. bandwidth lê, escreve e copia
 * com uma thread presa em cada CPU da lista.
 *
 * Cada medida traz as causas de erro junto: faltas de página durante a medição, trocas de contexto,
 * páginas grandes que o kernel deu de fato, e o relógio da CPU antes e depois. Esse relógio não é
 * o do cpufreq: ele sai de uma cadeia de somas dependentes, que gasta um ciclo por soma.
 *
 * Saída, uma linha por medida: "H chave valor", "L ..." e "B ...", com as colunas em "C ...".
 * Código 4: a soma não bateu. Pare tudo, volte o perfil e não use mais o ponto que estava em teste.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/utsname.h>
#include <time.h>
#include <unistd.h>

#define LINE 64UL
#define KIB 1024UL
#define MAX_THREADS 16
#define MAX_SIZES 32
#define MAX_REPEAT 25

struct node {
	struct node *next;
	uint64_t index;
	uint64_t pad[LINE / 8 - 2];
};

static int corrupt; /* só para o teste: troca um bit depois de preencher */

static double now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC_RAW, &t);
	return t.tv_sec * 1e9 + t.tv_nsec;
}

static uint64_t mix(uint64_t x)
{
	x ^= x >> 30;
	x *= 0xbf58476d1ce4e5b9ULL;
	x ^= x >> 27;
	x *= 0x94d049bb133111ebULL;
	return x ^ x >> 31;
}

static int pin(int cpu)
{
	cpu_set_t set;

	CPU_ZERO(&set);
	CPU_SET(cpu, &set);
	return sched_setaffinity(0, sizeof(set), &set);
}

/*
 * Relógio de verdade da CPU em MHz: 64 somas que dependem uma da outra gastam 64 ciclos. A parcela
 * fica em um registrador, porque há processador que resolve soma com constante sem gastar ciclo.
 */
static double clock_mhz(void)
{
	double best = 0;

	for (int try = 0; try < 5; try++) {
		uint64_t n = 100000, x = 0, one = 1;
		double t = now();
#ifdef __aarch64__
		__asm__ volatile("1:\n .rept 64\n add %0, %0, %2\n .endr\n subs %1, %1, #1\n b.ne 1b" : "+r"(x), "+r"(n) : "r"(one) : "cc");
#else
		__asm__ volatile("1:\n .rept 64\n add %2, %0\n .endr\n dec %1\n jne 1b" : "+r"(x), "+r"(n) : "r"(one) : "cc");
#endif
		t = now() - t;
		if (x != 6400000)
			return -1;
		if (6400000 / t * 1000 > best)
			best = 6400000 / t * 1000;
	}
	return best;
}

struct noise {
	long minor, major, preempted;
};

static struct noise noise(void)
{
	struct rusage r;

	getrusage(RUSAGE_THREAD, &r);
	return (struct noise){ r.ru_minflt, r.ru_majflt, r.ru_nivcsw };
}

/* Quanto da área ficou em páginas grandes, em KiB. Pedir não garante. */
static long huge_kib(const void *area)
{
	char line[256];
	unsigned long from, to;
	long kib = 0, inside = 0;
	FILE *f = fopen("/proc/self/smaps", "r");

	while (f && fgets(line, sizeof(line), f)) {
		if (sscanf(line, "%lx-%lx ", &from, &to) == 2)
			inside = (unsigned long)area >= from && (unsigned long)area < to;
		else if (inside && sscanf(line, "AnonHugePages: %ld", &kib) == 1)
			break;
	}
	if (f)
		fclose(f);
	return kib;
}

static void *area(unsigned long bytes, int thp)
{
	unsigned long align = 2UL << 20, len = bytes + align;
	unsigned char *raw = mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0), *at;

	if (raw == MAP_FAILED)
		return NULL;
	at = (unsigned char *)(((uintptr_t)raw + align - 1) & ~(align - 1));
	madvise(at, bytes, thp ? MADV_HUGEPAGE : MADV_NOHUGEPAGE);
	memset(at, 0, bytes); /* todas as faltas acontecem aqui, antes de medir */
	return at;
}

static int by_value(const void *a, const void *b)
{
	double x = *(const double *)a, y = *(const double *)b;

	return x < y ? -1 : x > y;
}

/* ---- latência ---- */

/* Um só ciclo por todas as linhas (Sattolo): nenhum passo volta antes de passar por todas. */
static void link_nodes(struct node *n, unsigned long count)
{
	uint32_t *order = malloc(count * sizeof(*order));
	uint64_t state = count;

	for (unsigned long i = 0; i < count; i++)
		order[i] = i;
	for (unsigned long i = count - 1; i > 0; i--) {
		unsigned long j = (state = mix(state + 0x9e3779b97f4a7c15ULL)) % i;
		uint32_t t = order[i];

		order[i] = order[j];
		order[j] = t;
	}
	for (unsigned long i = 0; i < count; i++) {
		n[order[i]].next = &n[order[(i + 1) % count]];
		n[order[i]].index = order[i];
	}
	free(order);
}

static struct node *chase(struct node *p, unsigned long steps)
{
	while (steps--) {
		p = p->next;
		__asm__ volatile("" : "+r"(p)); /* o compilador não pode adivinhar o próximo */
	}
	return p;
}

/* A volta inteira tem que passar por todas as linhas e terminar no começo. */
static int circle_is_whole(struct node *start, unsigned long count)
{
	uint64_t sum = 0;
	struct node *p = start;

	for (unsigned long i = 0; i < count; i++) {
		sum += p->index;
		p = p->next;
	}
	return p == start && sum == (uint64_t)count * (count - 1) / 2;
}

static int latency(int cpu, const unsigned long *sizes, int nsizes, int thp, int repeat)
{
	printf("C L cpu kib ns_mediana ns_melhor mhz_antes mhz_depois paginas_grandes_kib faltas trocas soma\n");
	for (int s = 0; s < nsizes; s++) {
		unsigned long bytes = sizes[s] * KIB, count = bytes / LINE, steps;
		struct node *n = area(bytes, thp), *p;
		double took[MAX_REPEAT], before, after;
		struct noise a, b;
		int whole;

		if (!n) {
			fprintf(stderr, "sem memória para %lu KiB\n", sizes[s]);
			return 1;
		}
		link_nodes(n, count);
		if (corrupt)
			n[count / 2].index ^= 1;
		steps = count > 200000 ? count : 200000 / count * count;
		p = chase(n, steps); /* aquece cache e TLB */
		before = clock_mhz();
		a = noise();
		for (int r = 0; r < repeat; r++) {
			double t = now();

			p = chase(p, steps);
			took[r] = (now() - t) / steps;
		}
		b = noise();
		after = clock_mhz();
		whole = p == n && circle_is_whole(n, count);
		qsort(took, repeat, sizeof(took[0]), by_value);
		printf("L %d %lu %.2f %.2f %.0f %.0f %ld %ld %ld %s\n", cpu, sizes[s], took[repeat / 2], took[0], before, after, huge_kib(n), b.minor - a.minor + b.major - a.major,
		       b.preempted - a.preempted, whole ? "ok" : "ERRADA");
		fflush(stdout);
		munmap(n, bytes);
		if (!whole)
			return 4;
	}
	return 0;
}

/* ---- banda ---- */

enum { READ, WRITE, COPY, OPS };
static const char *const OP[] = { "leitura", "escrita", "copia" };

static uint64_t read_all(const uint64_t *p, unsigned long bytes)
{
	uint64_t sum = 0;

#ifdef __aarch64__
	const uint64_t *end = p + bytes / 8;

	__asm__ volatile("movi v16.2d, #0\n movi v17.2d, #0\n movi v18.2d, #0\n movi v19.2d, #0\n"
			 "1: ldp q0, q1, [%1]\n ldp q2, q3, [%1, #32]\n add %1, %1, #64\n"
			 "add v16.2d, v16.2d, v0.2d\n add v17.2d, v17.2d, v1.2d\n add v18.2d, v18.2d, v2.2d\n add v19.2d, v19.2d, v3.2d\n"
			 "cmp %1, %2\n b.lo 1b\n"
			 "add v16.2d, v16.2d, v17.2d\n add v18.2d, v18.2d, v19.2d\n add v16.2d, v16.2d, v18.2d\n addp d16, v16.2d\n fmov %0, d16"
			 : "=r"(sum), "+r"(p) : "r"(end) : "v0", "v1", "v2", "v3", "v16", "v17", "v18", "v19", "cc", "memory");
#else
	for (unsigned long i = 0; i < bytes / 8; i++)
		sum += p[i];
	__asm__ volatile("" : "+r"(sum));
#endif
	return sum;
}

static void write_all(uint64_t *p, unsigned long bytes, uint64_t value)
{
#ifdef __aarch64__
	uint64_t *end = p + bytes / 8;

	__asm__ volatile("dup v0.2d, %2\n1: stp q0, q0, [%0]\n stp q0, q0, [%0, #32]\n add %0, %0, #64\n cmp %0, %1\n b.lo 1b" : "+r"(p) : "r"(end), "r"(value) : "v0", "cc", "memory");
#else
	for (unsigned long i = 0; i < bytes / 8; i++)
		p[i] = value;
	__asm__ volatile("" : : "r"(p) : "memory");
#endif
}

static void copy_all(uint64_t *to, const uint64_t *from, unsigned long bytes)
{
#ifdef __aarch64__
	uint64_t *end = to + bytes / 8;

	__asm__ volatile("1: ldp q0, q1, [%1]\n ldp q2, q3, [%1, #32]\n add %1, %1, #64\n stp q0, q1, [%0]\n stp q2, q3, [%0, #32]\n add %0, %0, #64\n cmp %0, %2\n b.lo 1b"
			 : "+r"(to), "+r"(from) : "r"(end) : "v0", "v1", "v2", "v3", "cc", "memory");
#else
	memcpy(to, from, bytes);
	__asm__ volatile("" : : "r"(to) : "memory");
#endif
}

struct worker {
	pthread_t thread;
	pthread_barrier_t *gate;
	int cpu, thp, repeat, wrong, failed;
	unsigned long bytes;
	double took[OPS][MAX_REPEAT];
	struct noise during;
};

static void *work(void *arg)
{
	struct worker *w = arg;
	unsigned long half = w->bytes / 2, words = half / 8, loops = (64UL << 20) / w->bytes + 1;
	uint64_t *a, *b, want = 0;
	struct noise from, to;

	w->failed = pin(w->cpu);
	a = area(half, w->thp);
	b = area(half, w->thp);
	w->failed |= !a || !b;
	for (unsigned long i = 0; !w->failed && i < words; i++)
		want += a[i] = mix(i + w->cpu * 1000003UL);
	if (corrupt && !w->failed)
		a[words / 2] ^= 1UL << 17;
	from = noise();
	for (int op = 0; op < OPS; op++) {
		for (int r = 0; r < w->repeat; r++) {
			double t;

			pthread_barrier_wait(w->gate);
			t = now();
			for (unsigned long n = 0; !w->failed && n < loops; n++) {
				if (op == READ)
					w->wrong |= read_all(a, half) != want;
				else if (op == WRITE)
					write_all(b, half, n + 1);
				else
					copy_all(b, a, half);
			}
			pthread_barrier_wait(w->gate); /* o tempo é o da mais lenta */
			w->took[op][r] = now() - t;
			if (op == WRITE && !w->failed)
				w->wrong |= read_all(b, half) != words * loops;
			if (op == COPY && !w->failed)
				w->wrong |= !!memcmp(a, b, half);
		}
	}
	to = noise();
	w->during = (struct noise){ to.minor - from.minor, to.major - from.major, to.preempted - from.preempted };
	return NULL;
}

static int bandwidth(const int *cpus, int ncpus, const unsigned long *sizes, int nsizes, int thp, int repeat)
{
	static struct worker w[MAX_THREADS];

	printf("C B operacao cpus kib_por_cpu mbs_mediana mbs_melhor faltas trocas soma\n");
	for (int s = 0; s < nsizes; s++) {
		unsigned long bytes = sizes[s] * KIB, loops = (64UL << 20) / bytes + 1;
		pthread_barrier_t gate;
		long faults = 0, preempted = 0;
		int wrong = 0;

		pthread_barrier_init(&gate, NULL, ncpus);
		for (int i = 0; i < ncpus; i++) {
			w[i] = (struct worker){ .gate = &gate, .cpu = cpus[i], .thp = thp, .repeat = repeat, .bytes = bytes };
			if (pthread_create(&w[i].thread, NULL, work, &w[i])) {
				fprintf(stderr, "não criei a thread: %s\n", strerror(errno));
				return 1;
			}
		}
		for (int i = 0; i < ncpus; i++) {
			pthread_join(w[i].thread, NULL);
			if (w[i].failed) {
				fprintf(stderr, "CPU %d indisponível ou sem memória\n", cpus[i]);
				return 1;
			}
			wrong |= w[i].wrong;
			faults += w[i].during.minor + w[i].during.major;
			preempted += w[i].during.preempted;
		}
		pthread_barrier_destroy(&gate);
		for (int op = 0; op < OPS; op++) {
			double *took = w[0].took[op], total = (double)bytes / 2 * loops * ncpus;

			qsort(took, repeat, sizeof(took[0]), by_value);
			/* A cópia lê e escreve, então move o dobro. */
			printf("B %s %d %lu %.0f %.0f %ld %ld %s\n", OP[op], ncpus, sizes[s], total * (1 + (op == COPY)) / took[repeat / 2] * 1000, total * (1 + (op == COPY)) / took[0] * 1000, faults,
			       preempted, wrong ? "ERRADA" : "ok");
		}
		fflush(stdout);
		if (wrong)
			return 4;
	}
	return 0;
}

/* ---- entrada ---- */

static int numbers(char *text, unsigned long *out, int max)
{
	int n = 0;

	for (char *at = strtok(text, ","); at; at = strtok(NULL, ",")) {
		char *end;
		unsigned long v = strtoul(at, &end, 10);

		if (*end || n == max)
			return 0;
		out[n++] = v;
	}
	return n;
}

static int usage(void)
{
	fprintf(stderr, "uso: mem_probe latency --cpu N --sizes KIB,... [--pages 4k|thp] [--repeat N]\n"
			"     mem_probe bandwidth --cpus N,... --sizes KIB,... [--pages 4k|thp] [--repeat N]\n");
	return 2;
}

int main(int argc, char **argv)
{
	unsigned long sizes[MAX_SIZES], list[MAX_THREADS], biggest = 0, free_kib = 0;
	int cpus[MAX_THREADS], ncpus = 0, nsizes = 0, thp = 0, repeat = 5, slow;
	struct utsname u;
	char line[128];
	FILE *f;

	if (argc < 2 || (strcmp(argv[1], "latency") && strcmp(argv[1], "bandwidth")) || argc % 2)
		return usage();
	slow = !strcmp(argv[1], "latency");
	for (int i = 2; i < argc; i += 2) {
		if (!strcmp(argv[i], "--sizes"))
			nsizes = numbers(argv[i + 1], sizes, MAX_SIZES);
		else if (!strcmp(argv[i], slow ? "--cpu" : "--cpus"))
			ncpus = numbers(argv[i + 1], list, slow ? 1 : MAX_THREADS);
		else if (!strcmp(argv[i], "--pages") && (!strcmp(argv[i + 1], "4k") || !strcmp(argv[i + 1], "thp")))
			thp = argv[i + 1][0] == 't';
		else if (!strcmp(argv[i], "--repeat"))
			repeat = atoi(argv[i + 1]);
		else if (!strcmp(argv[i], "--corrupt"))
			corrupt = atoi(argv[i + 1]);
		else
			return usage();
	}
	if (!nsizes || !ncpus || repeat < 1 || repeat > MAX_REPEAT)
		return usage();
	for (int i = 0; i < nsizes; i++) {
		if (sizes[i] < 4 || sizes[i] > 1UL << 20 || sizes[i] & (sizes[i] - 1))
			return usage();
		biggest = sizes[i] > biggest ? sizes[i] : biggest;
	}
	for (int i = 0; i < ncpus; i++)
		cpus[i] = list[i];
	/* Um quarto do que há livre. Com mais, o Android fecha apps e a medida vira outra coisa. */
	f = fopen("/proc/meminfo", "r");
	while (f && fgets(line, sizeof(line), f))
		sscanf(line, "MemAvailable: %lu", &free_kib);
	if (f)
		fclose(f);
	if (biggest * ncpus > free_kib / 4) {
		fprintf(stderr, "%lu KiB pedidos e %lu livres: use no máximo um quarto\n", biggest * ncpus, free_kib);
		return 1;
	}
	if (pin(cpus[0])) {
		fprintf(stderr, "CPU %d indisponível: %s\n", cpus[0], strerror(errno));
		return 1;
	}
	uname(&u);
	printf("H kernel %s\nH pagina %ld\nH pedido %s\nH repeticoes %d\n", u.release, sysconf(_SC_PAGESIZE), thp ? "thp" : "4k", repeat);
	return slow ? latency(cpus[0], sizes, nsizes, thp, repeat) : bandwidth(cpus, ncpus, sizes, nsizes, thp, repeat);
}
