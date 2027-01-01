// SPDX-License-Identifier: Apache-2.0
/*
 * Mede o disco com um arquivo descartável. Quem compila, envia e apaga é o tools/measure.py.
 *
 *     disk_probe <arquivo novo> <MiB> <segundos por fase>
 *
 * Uma operação por vez e sem cache (O_DIRECT), como um app que espera a leitura. Grava só no
 * arquivo pedido, que não pode existir antes e some no fim, mesmo se o programa for interrompido.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define SMALL 4096
#define LARGE (512 << 10)
#define SAMPLES 1000000

static const char *path;
static int fd = -1;
static uint64_t size, written, seed = 88172645463325252ull;
static atomic_bool stop;
static void *block, *chunk;
static uint32_t samples[SAMPLES];

static void quit(int sig)
{
	unlink(path);
	_exit(128 + sig);
}

static void fail(const char *what)
{
	fprintf(stderr, "%s: %s\n", what, strerror(errno));
	if (fd >= 0)
		unlink(path);
	exit(1);
}

static uint64_t now(void)
{
	struct timespec t;

	clock_gettime(CLOCK_MONOTONIC, &t);
	return t.tv_sec * 1000000000ull + t.tv_nsec;
}

static uint64_t next(void)
{
	seed ^= seed << 13;
	seed ^= seed >> 7;
	return seed ^= seed << 17;
}

static void *background(void *unused)
{
	for (uint64_t at = 0; !stop; at = (at + LARGE) % size, written += LARGE)
		if (pwrite(fd, chunk, LARGE, at) != LARGE)
			fail("gravação");
	return unused;
}

static int order(const void *a, const void *b)
{
	uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;

	return (x > y) - (x < y);
}

/* Tempo, em ms, que percent% das operações não passam. */
static double phase(int sync, int seconds, int percent)
{
	uint64_t last = now(), end = last + seconds * 1000000000ull;
	size_t n = 0;

	while (last < end && n < SAMPLES) {
		uint64_t at = next() % (size / SMALL) * SMALL, after;

		if ((sync ? pwrite(fd, block, SMALL, at) : pread(fd, block, SMALL, at)) != SMALL || (sync && fdatasync(fd)))
			fail(sync ? "gravação" : "leitura");
		after = now();
		samples[n++] = after - last > UINT32_MAX ? UINT32_MAX : after - last;
		last = after;
	}
	qsort(samples, n, sizeof(*samples), order);
	return samples[(n - 1) * percent / 100] / 1e6;
}

int main(int argc, char **argv)
{
	int seconds = argc == 4 ? atoi(argv[3]) : 0;
	double idle, sync, busy, rate;
	pthread_t thread;
	uint64_t begin;

	size = argc == 4 ? strtoull(argv[2], NULL, 10) << 20 : 0;
	if (!size || seconds < 1) {
		fprintf(stderr, "uso: disk_probe <arquivo novo> <MiB> <segundos por fase>\n");
		return 2;
	}
	path = argv[1];
	if (posix_memalign(&block, SMALL, SMALL) || posix_memalign(&chunk, SMALL, LARGE))
		fail("memória");
	fd = open(path, O_CREAT | O_EXCL | O_RDWR | O_DIRECT | O_CLOEXEC, 0600);
	if (fd < 0)
		fail(path);
	for (const int *s = (const int[]){ SIGHUP, SIGINT, SIGPIPE, SIGTERM, 0 }; *s; s++)
		signal(*s, quit);
	for (size_t i = 0; i < LARGE / sizeof(uint64_t); i++)
		((uint64_t *)chunk)[i] = next();
	for (uint64_t at = 0; at < size; at += LARGE)
		if (pwrite(fd, chunk, LARGE, at) != LARGE)
			fail("gravação");
	if (fsync(fd))
		fail("fsync");

	idle = phase(0, seconds, 50);
	sync = phase(1, seconds, 50);
	begin = now();
	if (pthread_create(&thread, NULL, background, NULL))
		fail("thread");
	busy = phase(0, seconds, 99);
	stop = 1;
	pthread_join(thread, NULL);
	rate = written / 1e6 / ((now() - begin) / 1e9);
	unlink(path);

	/* cenário, métrica, unidade e valor, como o measure.py lê */
	printf("disk-read read-4k-p50 ms %.4f\n", idle);
	printf("disk-fsync write-4k-p50 ms %.4f\n", sync);
	printf("disk-busy read-4k-p99 ms %.4f\n", busy);
	printf("disk-busy-write write-512k MB/s %.1f\n", rate);
	return 0;
}
