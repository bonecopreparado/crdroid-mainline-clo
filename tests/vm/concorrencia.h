/* SPDX-License-Identifier: Apache-2.0 */
/*
 * Parte de cpu.c: quem espera por quem. Herança de prioridade no Binder, no futex e no mutex do
 * kernel, tempo real com a CPU ocupada, fork e exec.
 *
 * O servidor roda em outro processo e é o gerente de contexto de um dos três dispositivos. Cada
 * chamada diz quanto trabalho fazer e volta com a prioridade que a thread dele tinha durante a
 * chamada e a que ficou depois da resposta anterior.
 */
#include <grp.h>
#include <linux/futex.h>
#include <signal.h>
#include <sys/wait.h>

#include "binder.h"

struct prio { int32_t policy, nice, rt; };
struct ask { uint32_t kind, loops; int64_t work; int32_t nice; };
struct answer { struct prio during, after, oneway; int32_t bad, calls; };
enum { PLAIN, ONEWAY, NESTED };

static struct prio prio_now(void)
{
	struct sched_param p = { 0 };

	sched_getparam(0, &p);
	return (struct prio){ sched_getscheduler(0) & ~0x40000000, getpriority(PRIO_PROCESS, syscall(SYS_gettid)), p.sched_priority };
}

static void prio_set(int policy, int value)
{
	struct sched_param p = { .sched_priority = policy == SCHED_OTHER ? 0 : value };

	sched_setscheduler(0, policy, &p);
	if (policy == SCHED_OTHER)
		setpriority(PRIO_PROCESS, syscall(SYS_gettid), value);
}

static int prio_is(struct prio p, struct prio want)
{
	return p.policy == want.policy && (p.policy ? p.rt == want.rt : p.nice == want.nice);
}

static const char *prio_text(struct prio p)
{
	static char text[8][24];
	static int n;

	n = (n + 1) % 8;
	snprintf(text[n], sizeof(text[n]), p.policy ? "%s %d" : "%s%d", p.policy == SCHED_FIFO ? "FIFO" : p.policy ? "política ?" : "nice ", p.policy ? p.rt : p.nice);
	return text[n];
}

/* Devolve uma resposta ou faz uma chamada. Libera antes o pacote que acabou de ler. */
static int binder_send(int fd, uint32_t cmd, uint32_t handle, uint32_t flags, const void *data, size_t size, binder_uintptr_t *offsets, binder_uintptr_t done)
{
	struct __attribute__((packed)) {
		uint32_t free_cmd; binder_uintptr_t buffer;
		uint32_t cmd; struct binder_transaction_data t;
	} out = { .free_cmd = BC_FREE_BUFFER, .buffer = done, .cmd = cmd };
	size_t skip = done ? 0 : offsetof(typeof(out), cmd);

	out.t.target.handle = handle;
	out.t.flags = flags;
	out.t.data_size = size;
	out.t.data.ptr.buffer = (uintptr_t)data;
	if (offsets) {
		out.t.offsets_size = sizeof(*offsets);
		out.t.data.ptr.offsets = (uintptr_t)offsets;
	}
	return binder_io(fd, (char *)&out + skip, sizeof(out) - skip, NULL, 0, NULL);
}

/* Espera a resposta. No meio do caminho atende as chamadas aninhadas que o servidor fizer. */
static int binder_wait(int fd, void *reply, size_t size, int want_nice, int *bad)
{
	uint8_t buf[512];
	size_t n;

	for (;;) {
		struct binder_transaction_data *t;
		int rc = binder_io(fd, NULL, 0, buf, sizeof(buf), &n);

		if (rc)
			return rc;
		if (find_txn(buf, n, BR_FAILED_REPLY) || find_txn(buf, n, BR_DEAD_REPLY))
			return -EPIPE;
		t = find_txn(buf, n, BR_TRANSACTION);
		if (t) {
			static const uint32_t ok = 1;

			*bad += getpriority(PRIO_PROCESS, syscall(SYS_gettid)) != want_nice;
			binder_send(fd, BC_REPLY, 0, 0, &ok, sizeof(ok), NULL, t->data.ptr.buffer);
			continue;
		}
		t = find_txn(buf, n, BR_REPLY);
		if (!t)
			continue;
		if (reply)
			memcpy(reply, (void *)(uintptr_t)t->data.ptr.buffer, size < t->data_size ? size : t->data_size);
		/* O pacote volta para o kernel na próxima escrita. Aqui basta um de cada vez. */
		{
			struct __attribute__((packed)) { uint32_t cmd; binder_uintptr_t buffer; } drop = { BC_FREE_BUFFER, t->data.ptr.buffer };

			return binder_io(fd, &drop, sizeof(drop), NULL, 0, NULL);
		}
	}
}

struct server { const char *dev; uint32_t flags; int cpu, nice, uid, rlimit_nice, deadline; pid_t pid; };

static int serve_ready;

/* Não é a thread principal do processo, que fica com outra prioridade. Assim uma não passa pela outra. */
static void *serve(void *arg)
{
	const struct server *s = arg;
	struct flat_binder_object obj = { .hdr.type = BINDER_TYPE_BINDER, .flags = s->flags };
	uint32_t enter = BC_ENTER_LOOPER;
	struct answer a = { 0 };
	struct prio after;
	uint8_t buf[512];
	void *map;
	size_t n;
	int fd, rc;

	pin(s->cpu);
	prio_set(SCHED_OTHER, s->nice);
	after = prio_now();
	fd = binder_open(s->dev, &map);
	rc = fd < 0 ? fd : ioctl(fd, BINDER_SET_CONTEXT_MGR_EXT, &obj) ? -errno : 0;
	if (s->uid) {
		struct rlimit r = { s->rlimit_nice, s->rlimit_nice }, zero = { 0, 0 };

		setrlimit(RLIMIT_NICE, &r);
		setrlimit(RLIMIT_RTPRIO, &zero);
		if (setgroups(0, NULL) || setgid(s->uid) || setuid(s->uid))
			rc = -errno;
	}
	if (s->deadline) {
		struct attr d = { .policy = 6 /* SCHED_DEADLINE */, .runtime = 2 * MS, .deadline = 10 * MS, .period = 10 * MS };

		rc = rc ? rc : attr_set(&d) ? -errno : 0;
	}
	if (write(serve_ready, &rc, sizeof(rc)) != sizeof(rc) || rc)
		_exit(1);
	binder_io(fd, &enter, sizeof(enter), NULL, 0, NULL);
	for (;;) {
		struct binder_transaction_data *t;
		struct flat_binder_object back;
		struct ask ask;

		if (binder_io(fd, NULL, 0, buf, sizeof(buf), &n))
			_exit(2);
		t = find_txn(buf, n, BR_TRANSACTION);
		if (!t)
			continue;
		memcpy(&ask, (void *)(uintptr_t)t->data.ptr.buffer, sizeof(ask));
		a.during = prio_now();
		a.after = after;
		a.calls++;
		work(ask.work);
		if (ask.kind == ONEWAY) {
			struct __attribute__((packed)) { uint32_t cmd; binder_uintptr_t buffer; } drop = { BC_FREE_BUFFER, t->data.ptr.buffer };

			a.oneway = a.during;
			binder_io(fd, &drop, sizeof(drop), NULL, 0, NULL);
			continue;
		}
		if (ask.kind == NESTED) {
			static const uint32_t ping = 1;

			/* Chama de volta a thread que está esperando, uma vez depois da outra, sem pausa. */
			memcpy(&back, (void *)(uintptr_t)(t->data.ptr.buffer + sizeof(ask)), sizeof(back));
			prio_set(SCHED_OTHER, ask.nice);
			a.bad = 0;
			for (n = 0; n < ask.loops; n++) {
				int ignored = 0;

				if (binder_send(fd, BC_TRANSACTION, back.handle, 0, &ping, sizeof(ping), NULL, 0) || binder_wait(fd, NULL, 0, 0, &ignored))
					a.bad++;
			}
		}
		if (binder_send(fd, BC_REPLY, 0, 0, &a, sizeof(a), NULL, t->data.ptr.buffer))
			_exit(3);
		after = prio_now();
	}
}

static int server_start(struct server *s)
{
	int p[2], rc = -1;

	if (pipe(p))
		return -errno;
	s->pid = fork();
	if (!s->pid) {
		pthread_t id;

		serve_ready = p[1];
		prio_set(SCHED_OTHER, 1);
		pthread_create(&id, NULL, serve, s);
		pthread_join(id, NULL);
		_exit(4);
	}
	close(p[1]);
	if (read(p[0], &rc, sizeof(rc)) != sizeof(rc))
		rc = -EIO;
	close(p[0]);
	return rc;
}

static void server_stop(struct server *s)
{
	kill(s->pid, SIGKILL);
	waitpid(s->pid, NULL, 0);
}

static int call(int fd, struct ask ask, struct answer *a)
{
	int bad = 0, rc = binder_send(fd, BC_TRANSACTION, 0, ask.kind == ONEWAY ? TF_ONE_WAY : 0, &ask, sizeof(ask), NULL, 0);

	return rc || ask.kind == ONEWAY ? rc : binder_wait(fd, a, sizeof(*a), 0, &bad);
}

#define NICE(n) ((struct prio){ SCHED_OTHER, n, 0 })
#define FIFO(n) ((struct prio){ SCHED_FIFO, 0, n })

/* Uma chamada com esta prioridade, e outra com a do servidor para saber com qual ele ficou. */
static void check_inherit(const char *name, int fd, int policy, int value, struct prio want, int own)
{
	struct answer a = { 0 }, b = { 0 };
	int rc;

	prio_set(policy, value);
	rc = call(fd, (struct ask){ 0 }, &a);
	prio_set(SCHED_OTHER, 0);
	rc |= call(fd, (struct ask){ 0 }, &b);
	CHECK(name, !rc && prio_is(a.during, want) && prio_is(b.after, NICE(own)),
	      "rc=%d, atendeu com %s, esperado %s, e voltou a %s", rc, prio_text(a.during), prio_text(want), prio_text(b.after));
}

#define RUST_EVENT TRACE "events/rust_binder/binder_set_priority/enable"

/* Roda sem -icount, com os núcleos da VM em paralelo de verdade: aqui interessam as corridas. */
static void check_binder(void)
{
	/* 19 é o que a libbinder manda quando o serviço não pede nada. */
	struct server plain = { "/dev/binderfs/binder", 19, 1, 5 }, rt = { "/dev/binderfs/hwbinder", 19 | 0x800, 1, 5 };
	struct server floor = { "/dev/binderfs/vndbinder", 0xff & -15, 1, 5 }, poor = { "/dev/binderfs/binder", 19 | 0x800, 1, 5, 1000, 20 };
	/* Sem núcleo fixo, que essa política não aceita. */
	struct server late = { "/dev/binderfs/hwbinder", 19, -1, 5, .deadline = 1 };
	struct answer a = { 0 };
	int fd, rc, bad, i;
	void *map;

	mkdir("/dev/binderfs", 0755);
	rc = mount("binder", "/dev/binderfs", "binder", 0, NULL) ? -errno : 0;
	rc = rc ? rc : server_start(&plain);
	CHECK("binder-servidor", !rc, "rc=%d", rc);
	if (rc)
		return;
	pin(2);
	fd = binder_open(plain.dev, &map);
	rc = fd < 0 ? fd : call(fd, (struct ask){ 0 }, &a);
	CHECK("binder-responde", !rc && a.calls == 1, "rc=%d", rc);
	MEDE("binder-herda-prioridade", "chave", !access(RUST_EVENT, F_OK));
	if (access(RUST_EVENT, F_OK)) {
		server_stop(&plain);
		return;
	}
	check_inherit("binder-herda-mais-alta", fd, SCHED_OTHER, -10, NICE(-10), 5);
	check_inherit("binder-herda-mais-baixa", fd, SCHED_OTHER, 12, NICE(12), 5);
	check_inherit("binder-tempo-real-sem-permissao-do-no", fd, SCHED_FIFO, 10, NICE(0), 5);
	prio_set(SCHED_OTHER, -10);
	rc = call(fd, (struct ask){ .kind = ONEWAY }, NULL) | call(fd, (struct ask){ 0 }, &a);
	CHECK("binder-sem-espera-nao-herda", !rc && prio_is(a.oneway, NICE(5)), "rc=%d, atendeu com %s", rc, prio_text(a.oneway));
	prio_set(SCHED_OTHER, 0);

	/* O servidor fica livre quase junto com a chamada seguinte. Ela chega antes ou depois de ele voltar ao normal. */
	prio_set(SCHED_OTHER, -10);
	for (i = bad = rc = 0; i < 40000 && !rc; i++) {
		work(i % 97 * 400);
		rc = call(fd, (struct ask){ 0 }, &a);
		bad += a.during.nice != -10;
	}
	CHECK("binder-em-seguida", !rc && !bad, "rc=%d, %d de %d chamadas com a prioridade errada", rc, bad, i);

	/*
	 * Chamada de volta para a thread que espera. Ela tem nice -7, o servidor passa a 3, e cada
	 * chamada chega logo depois da resposta da anterior, antes ou depois de ela voltar ao normal.
	 */
	for (i = bad = rc = 0; i < 20 && !rc; i++) {
		struct __attribute__((packed)) { struct ask ask; struct flat_binder_object obj; } data = {
			.ask = { .kind = NESTED, .loops = 300, .nice = 3 },
			.obj = { .hdr.type = BINDER_TYPE_BINDER, .flags = 19, .binder = 0x1000, .cookie = 0x1000 },
		};
		binder_uintptr_t at = offsetof(typeof(data), obj);

		prio_set(SCHED_OTHER, -7);
		rc = binder_send(fd, BC_TRANSACTION, 0, 0, &data, sizeof(data), &at, 0);
		rc = rc ? rc : binder_wait(fd, &a, sizeof(a), 3, &bad);
		rc = rc ? rc : a.bad;
		bad += prio_now().nice != -7;
	}
	CHECK("binder-aninhada", !rc && !bad, "rc=%d, %d de 6000 chamadas com a prioridade errada", rc, bad);
	prio_set(SCHED_OTHER, 0);
	close(fd);
	server_stop(&plain);

	rc = server_start(&rt);
	fd = binder_open(rt.dev, &map);
	CHECK("binder-servidor-tempo-real", !rc && fd >= 0, "rc=%d", rc);
	check_inherit("binder-herda-tempo-real", fd, SCHED_FIFO, 10, FIFO(10), 5);
	close(fd);
	server_stop(&rt);

	rc = server_start(&floor);
	fd = binder_open(floor.dev, &map);
	CHECK("binder-servidor-com-piso", !rc && fd >= 0, "rc=%d", rc);
	check_inherit("binder-piso-do-no", fd, SCHED_OTHER, 0, NICE(-15), 5);
	check_inherit("binder-piso-do-no-com-tempo-real", fd, SCHED_FIFO, 10, NICE(-15), 5);
	close(fd);
	server_stop(&floor);

	rc = server_start(&poor);
	fd = binder_open(poor.dev, &map);
	CHECK("binder-servidor-com-limite", !rc && fd >= 0, "rc=%d", rc);
	check_inherit("binder-respeita-o-limite", fd, SCHED_OTHER, -10, NICE(0), 5);
	check_inherit("binder-respeita-o-limite-de-tempo-real", fd, SCHED_FIFO, 10, NICE(0), 5);
	close(fd);
	server_stop(&poor);

	/* Trocar a política dela pede um mutex, e o Binder chama isso com um spinlock na mão. */
	rc = server_start(&late);
	fd = binder_open(late.dev, &map);
	prio_set(SCHED_OTHER, -10);
	for (i = bad = 0; i < 50 && !rc; i++) {
		rc = call(fd, (struct ask){ 0 }, &a);
		bad += a.during.policy != 6;
	}
	CHECK("binder-deixa-deadline-em-paz", !rc && !bad, "rc=%d, %d de %d chamadas com outra política", rc, bad, i);
	prio_set(SCHED_OTHER, 0);
	close(fd);
	server_stop(&late);
}

/* ------------------------------------------------- medidas, com o relógio de instruções */

/*
 * A thread da interface chama um serviço a cada quadro, e o núcleo do serviço tem dono. Como nas
 * outras cenas, a fase muda a cada rodada: uma rodada só engana.
 */
static void measure_binder(void)
{
	enum { FRAMES = 60, CALLS = 3000 };
	struct server s = { "/dev/binderfs/binder", 19, 6, 0 };
	struct hog hogs[2] = { { .cpu = 6 }, { .cpu = 6 } };
	long *all = calloc(rounds * FRAMES, sizeof(*all)), t, begin;
	int i, r, fd, late = 0, best = FRAMES, worst = 0, total = rounds * FRAMES;
	struct answer a;
	void *map;

	mkdir("/dev/binderfs", 0755);
	if (mount("binder", "/dev/binderfs", "binder", 0, NULL) || server_start(&s))
		return;
	pin(7);
	fd = binder_open(s.dev, &map);
	for (i = 0; i < 2; i++) {
		prio_set(SCHED_OTHER, i ? -10 : 0);
		call(fd, (struct ask){ 0 }, &a);
		begin = now();
		for (int k = 0; k < CALLS; k++)
			call(fd, (struct ask){ 0 }, &a);
		say("MEDE", i ? "binder-chamada-de-nice-10" : "binder-chamada-mesma-prioridade", "%.0f ns", (double)(now() - begin) / CALLS);
	}
	for (r = 0; r < rounds; r++) {
		int mine = 0;

		usleep(60000 + r * 2700);
		stop = 0;
		pthread_barrier_init(&gate, NULL, 3);
		for (i = 0; i < 2; i++)
			pthread_create(&hogs[i].id, NULL, hog_main, &hogs[i]);
		pthread_barrier_wait(&gate);
		t = now();
		for (i = 0; i < FRAMES; i++) {
			long took;

			until(t += 8333333);
			work(1500000);
			call(fd, (struct ask){ .work = 1000000 }, &a);
			took = now() - t;
			all[r * FRAMES + i] = took;
			mine += took > 8333333;
			while (t + 8333333 < now())
				t += 8333333;
		}
		stop = 1;
		for (i = 0; i < 2; i++)
			pthread_join(hogs[i].id, NULL);
		late += mine;
		best = mine < best ? mine : best;
		worst = mine > worst ? mine : worst;
	}
	server_stop(&s);
	close(fd);
	prio_set(SCHED_OTHER, 0);
	qsort(all, total, sizeof(*all), by_value);
	MEDE("quadro-com-binder-p50", "ms", all[total / 2] / 1e6);
	MEDE("quadro-com-binder-p99", "ms", all[total * 99 / 100] / 1e6);
	MEDE("quadro-com-binder-atrasados", "%", 100.0 * late / total);
	MEDE("quadro-com-binder-melhor-rodada", "% de atrasados", 100.0 * best / FRAMES);
	MEDE("quadro-com-binder-pior-rodada", "% de atrasados", 100.0 * worst / FRAMES);
	free(all);
}

static uint32_t pi_lock;

static void *holder_main(void *arg)
{
	pin(7);
	prio_set(SCHED_OTHER, 19);
	pthread_barrier_wait(&gate);
	syscall(SYS_futex, &pi_lock, FUTEX_LOCK_PI, 0, NULL, NULL, 0);
	sem_post(&frame_done);
	work(MS);
	syscall(SYS_futex, &pi_lock, FUTEX_UNLOCK_PI, 0, NULL, NULL, 0);
	return arg;
}

/*
 * Tempo real espera um lock que está com uma tarefa de nice 19, e três de nice 0 querem a CPU. Sem
 * herança, quem está com o lock receberia 0,5% da CPU e levaria uns 200 ms.
 */
static void check_futex(void)
{
	struct hog hogs[3] = { { .cpu = 7 }, { .cpu = 7 }, { .cpu = 7 } };
	long begin, worst = 0;
	pthread_t id;
	int i, r;

	for (r = 0; r < 5; r++) {
		pi_lock = 0;
		stop = 0;
		sem_init(&frame_done, 0, 0);
		pthread_barrier_init(&gate, NULL, 5);
		pin(0);
		pthread_create(&id, NULL, holder_main, NULL);
		for (i = 0; i < 3; i++)
			pthread_create(&hogs[i].id, NULL, hog_main, &hogs[i]);
		pthread_barrier_wait(&gate);
		sem_wait(&frame_done);
		prio_set(SCHED_FIFO, 5);
		begin = now();
		syscall(SYS_futex, &pi_lock, FUTEX_LOCK_PI, 0, NULL, NULL, 0);
		begin = now() - begin;
		syscall(SYS_futex, &pi_lock, FUTEX_UNLOCK_PI, 0, NULL, NULL, 0);
		prio_set(SCHED_OTHER, 0);
		stop = 1;
		pthread_join(id, NULL);
		for (i = 0; i < 3; i++)
			pthread_join(hogs[i].id, NULL);
		worst = begin > worst ? begin : worst;
	}
	CHECK("futex-herda-tempo-real", worst < 10 * MS, "esperou até %.2f ms por um trecho de 1 ms", worst / 1e6);
}

static struct { int rounds, missed; long worst; } audio;

static void *audio_main(void *arg)
{
	long t;

	pin(7);
	prio_set(SCHED_FIFO, 3);
	pthread_barrier_wait(&gate);
	t = now();
	for (int i = 0; i < audio.rounds; i++) {
		long late;

		until(t += 5 * MS);
		late = now() - t;
		audio.worst = late > audio.worst ? late : audio.worst;
		work(MS);
		audio.missed += now() > t + 5 * MS;
	}
	return arg;
}

/* A thread de áudio toca a cada 5 ms enquanto a interface e o resto disputam o mesmo núcleo. */
static void check_audio(void)
{
	struct hog hogs[4] = { { .cpu = 7, .nice = -10 }, { .cpu = 7 }, { .cpu = 7 }, { .cpu = 7, .nice = 10 } };
	pthread_t id;
	int i;

	audio.rounds = 300;
	stop = 0;
	pthread_barrier_init(&gate, NULL, 6);
	pthread_create(&id, NULL, audio_main, NULL);
	for (i = 0; i < 4; i++)
		pthread_create(&hogs[i].id, NULL, hog_main, &hogs[i]);
	pthread_barrier_wait(&gate);
	pthread_join(id, NULL);
	stop = 1;
	for (i = 0; i < 4; i++)
		pthread_join(hogs[i].id, NULL);
	CHECK("audio-com-a-cpu-ocupada", !audio.missed, "%d de %d períodos perdidos, atraso de até %.0f us", audio.missed, audio.rounds, audio.worst / 1e3);
}

/* Os grupos de CPU do Android, com o peso que eles têm ao nascer. */
static int mount_groups(void)
{
	int ok;

	mkdir("/dev/cpuctl", 0755);
	ok = !mount("none", "/dev/cpuctl", "cgroup", 0, "cpu") && !mkdir("/dev/cpuctl/top-app", 0755) &&
	     !mkdir("/dev/cpuctl/foreground", 0755) && !mkdir("/dev/cpuctl/background", 0755);
	CHECK("grupos-de-cpu", ok && number("/dev/cpuctl/top-app/cpu.shares") == 1024 && number("/dev/cpuctl/background/cpu.shares") == 1024,
	      "errno=%d, peso inicial %ld e %ld", errno, number("/dev/cpuctl/top-app/cpu.shares"), number("/dev/cpuctl/background/cpu.shares"));
	return ok;
}

/*
 * A mesma interface e o mesmo jogo da parte "politica", mas com os grupos de CPU do Android: quem
 * desenha em top-app, quem ocupa em background. O peso é do grupo inteiro, então o nice da thread
 * não vale contra o outro grupo. Primeiro com pesos iguais, como nasce no r8q, e depois com 5% para
 * o fundo, como nos telefones do Google.
 */
static void measure_groups(void)
{
	static const struct scene scenes[] = {
		{ .name = "interface-em-grupos", .period = 8333333, .ui = 1500000, .render = 2500000, .ui_nice = -10, .frames = 60, .hogs = { { 2, 0 } }, .front = "top-app", .back = "background" },
		{ .name = "jogo-em-grupos", .period = 16666666, .ui = 6 * MS, .render = 4 * MS, .frames = 40, .jobs = 3, .job = 1000000, .hogs = { { 1, 0 } }, .front = "top-app", .back = "background" },
	};
	int i, k, ok = mount_groups();

	for (k = 0; ok && k < 2; k++) {
		if (k)
			put("/dev/cpuctl/background/cpu.shares", "51");
		for (i = 0; i < 2; i++)
			run_scene(&scenes[i], 7, k ? "-fundo-5" : "");
	}
}

#define OUT_MUTEX(field, unit, value) (snprintf(name, sizeof(name), "interface-e-mutex-%s%s", field, names[k]), MEDE(name, unit, value))

static int shared_pipe[2];
static long in_lock;

/*
 * Trabalho de fundo que passa parte do tempo com um mutex do kernel: write() e read() copiam 64 KiB
 * com o mutex do pipe. O resto é trabalho dele.
 */
static void *holder_of_mutex(void *arg)
{
	struct hog *h = arg;
	static char data[65536];
	long begin = 0, all = now(), t;

	pin(h->cpu);
	join_group(h->group);
	pthread_barrier_wait(&gate);
	while (!stop) {
		t = now();
		if (write(shared_pipe[1], data, sizeof(data)) != sizeof(data) || read(shared_pipe[0], data, sizeof(data)) != sizeof(data))
			break;
		begin += now() - t;
		h->done++;
		work(100000);
	}
	in_lock = 100 * begin / (now() - all);
	return arg;
}

/*
 * A interface roda sozinha no Prime e, uma vez por quadro, pergunta quanto há no pipe. Isso pega o
 * mesmo mutex. Quem está com ele é do fundo e disputa um núcleo pequeno com duas tarefas de outro
 * grupo. Se perder a CPU com o mutex na mão, a interface espera a vez dele, a não ser que o kernel
 * empreste a dela: é o que o CONFIG_SCHED_PROXY_EXEC faz.
 *
 * Com -icount os núcleos ocupados dividem o relógio da VM. O núcleo 0 não para, então cada
 * milissegundo de trabalho da interface leva dois, e o quadro sem espera fica em 5 dos 8,3 ms.
 */
static void measure_mutex(void)
{
	enum { FRAMES = 60 };
	static const char *const names[] = { "", "-fundo-5" };
	long *all = calloc(rounds * FRAMES, sizeof(*all)), worst_wait, t, begin;
	struct hog holder, hogs[2];
	char name[96];
	int i, k, r, n, late, total = rounds * FRAMES, ok = mount_groups(), failed = 0;
	long done = 0;

	for (k = 0; ok && k < 2; k++) {
		late = worst_wait = 0;
		if (k)
			put("/dev/cpuctl/background/cpu.shares", "51");
		for (r = 0; r < rounds; r++) {
			failed += pipe2(shared_pipe, O_NONBLOCK) || fcntl(shared_pipe[1], F_SETPIPE_SZ, 65536) < 65536;
			holder = (struct hog){ .cpu = 0, .group = "background" };
			hogs[0] = hogs[1] = (struct hog){ .cpu = 0, .group = "foreground" };
			stop = 0;
			pthread_barrier_init(&gate, NULL, 4);
			pthread_create(&holder.id, NULL, holder_of_mutex, &holder);
			for (i = 0; i < 2; i++)
				pthread_create(&hogs[i].id, NULL, hog_main, &hogs[i]);
			pin(7);
			join_group("top-app");
			setpriority(PRIO_PROCESS, 0, -10);
			pthread_barrier_wait(&gate);
			usleep(20000 + r * 2700);
			t = now();
			for (i = 0; i < FRAMES; i++) {
				until(t += 8333333);
				work(1000000);
				begin = now();
				failed += ioctl(shared_pipe[0], FIONREAD, &n) != 0;
				begin = now() - begin;
				worst_wait = begin > worst_wait ? begin : worst_wait;
				work(1500000);
				all[r * FRAMES + i] = now() - t;
				late += now() - t > 8333333;
				while (t + 8333333 < now())
					t += 8333333;
			}
			stop = 1;
			pthread_join(holder.id, NULL);
			for (i = 0; i < 2; i++)
				pthread_join(hogs[i].id, NULL);
			setpriority(PRIO_PROCESS, 0, 0);
			done += holder.done;
			close(shared_pipe[0]);
			close(shared_pipe[1]);
		}
		qsort(all, total, sizeof(*all), by_value);
		OUT_MUTEX("quadro-p50", "ms", all[total / 2] / 1e6);
		OUT_MUTEX("quadro-p99", "ms", all[total * 99 / 100] / 1e6);
		OUT_MUTEX("quadros-atrasados", "%", 100.0 * late / total);
		OUT_MUTEX("maior-espera", "ms", worst_wait / 1e6);
	}
	CHECK("mutex-do-kernel", ok && !failed && done > 0, "%d erros, %ld voltas de quem está com o mutex, %ld%% do tempo com ele", failed, done, in_lock);
	free(all);
}

static int storm_pipe[2][2];
static struct stormer { pthread_t id; volatile pid_t tid; volatile long done; } stormers[12];

/* Disputa dois mutex do kernel sem parar. As duas últimas são de tempo real e pedem de vez em quando. */
static void *storm_main(void *arg)
{
	struct stormer *s = arg;
	int me = s - stormers, n;
	char data[4096] = { 0 };

	if (me >= 10)
		prio_set(SCHED_FIFO, 1 + me % 2);
	s->tid = syscall(SYS_gettid);
	pthread_barrier_wait(&gate);
	while (!stop) {
		int k = (s->done + me) % 2;

		if (me >= 10) {
			ioctl(storm_pipe[k][0], FIONREAD, &n);
			usleep(300);
		} else {
			n = write(storm_pipe[k][1], data, sizeof(data));
			n = read(storm_pipe[k][0], data, sizeof(data));
			ioctl(storm_pipe[!k][0], FIONREAD, &n);
		}
		s->done++;
	}
	return arg;
}

/*
 * Com a execução por procuração, quem espera um mutex continua na fila do processador. Aqui os
 * núcleos saem e voltam no meio da disputa, como em toda suspensão do telefone, e a prioridade e o
 * grupo de quem espera mudam, como o Android faz o tempo todo. Ninguém pode se perder no caminho.
 *
 * Roda duas vezes: com o relógio da simulação, que repete igual, e com os núcleos da VM em paralelo,
 * onde as corridas aparecem. O limite de 5 s é folgado porque a máquina de fora pode estar ocupada.
 */
static void stress_mutex(void)
{
	static const char *const groups[] = { "top-app", "foreground", "background" };
	const int COUNT = sizeof(stormers) / sizeof(*stormers);
	int i, cpu, turn, moved = 0, failed = 0, stuck = 0, worst = 0;
	long before[sizeof(stormers) / sizeof(*stormers)], total = 0;
	char path[64], tid[16];

	memset(stormers, 0, sizeof(stormers));
	for (i = 0; i < 2; i++)
		failed += pipe2(storm_pipe[i], O_NONBLOCK);
	pin(0);
	stop = 0;
	pthread_barrier_init(&gate, NULL, COUNT + 1);
	for (i = 0; i < COUNT; i++) {
		cpu_set_t any;
		pthread_attr_t attr;

		CPU_ZERO(&any);
		for (cpu = 0; cpu < 8; cpu++)
			CPU_SET(cpu, &any);
		pthread_attr_init(&attr);
		pthread_attr_setaffinity_np(&attr, sizeof(any), &any);
		failed += pthread_create(&stormers[i].id, &attr, storm_main, &stormers[i]) != 0;
	}
	prio_set(SCHED_FIFO, 50);
	pthread_barrier_wait(&gate);
	for (turn = 0; turn < 4; turn++) {
		for (cpu = 1; cpu < 8; cpu++) {
			for (i = 0; i < COUNT; i++)
				before[i] = stormers[i].done;
			snprintf(path, sizeof(path), "/sys/devices/system/cpu/cpu%d/online", cpu);
			failed += put(path, "0") != 0;
			i = (turn * 7 + cpu) % 10;
			snprintf(tid, sizeof(tid), "%d", stormers[i].tid);
			snprintf(path, sizeof(path), "/dev/cpuctl/%s/tasks", groups[(turn + cpu) % 3]);
			failed += put(path, tid) != 0;
			failed += setpriority(PRIO_PROCESS, stormers[(i + 3) % 10].tid, (turn * 5 + cpu) % 20 - 10) != 0;
			usleep(3000);
			snprintf(path, sizeof(path), "/sys/devices/system/cpu/cpu%d/online", cpu);
			failed += put(path, "1") != 0;
			/* Uma tarefa do fundo pode esperar a vez dela, mas não para sempre. */
			for (i = 0; i < 5000; i++) {
				int k, idle = 0;

				usleep(1000);
				for (k = 0; k < COUNT; k++)
					idle += stormers[k].done == before[k];
				if (!idle)
					break;
			}
			worst = i > worst ? i : worst;
			stuck += i == 5000;
			moved++;
		}
	}
	stop = 1;
	for (i = 0; i < COUNT; i++) {
		pthread_join(stormers[i].id, NULL);
		total += stormers[i].done;
	}
	prio_set(SCHED_OTHER, 0);
	CHECK("mutex-com-nucleos-saindo", !failed && !stuck, "%d saídas de núcleo, %d erros, %d vezes com alguém parado por 5 s, o pior andou em %d ms, %ld voltas", moved, failed, stuck, worst, total);
	for (i = 0; i < 2; i++) {
		close(storm_pipe[i][0]);
		close(storm_pipe[i][1]);
	}
}

static volatile int forking;

static void *forks_main(void *arg)
{
	volatile long *count = arg;
	char *const argv[] = { "init", "filho", NULL };

	pin(7);
	prio_set(SCHED_OTHER, 2);
	while (forking) {
		pid_t pid = vfork();
		int status = -1;

		if (!pid) {
			execv("/proc/self/exe", argv);
			_exit(99);
		}
		waitpid(pid, &status, 0);
		count[0]++;
		count[1] += !WIFEXITED(status) || WEXITSTATUS(status);
	}
	return arg;
}

/* O processo filho: confere que fork e exec mantêm a prioridade e faz um pouco de trabalho. */
static int child_main(void)
{
	struct prio p = prio_now();

	work(2 * MS);
	return p.policy != SCHED_OTHER || p.nice != 2;
}

/* Processos que nascem e morrem sem parar, como um script, contra a interface no mesmo núcleo. */
static void measure_forks(void)
{
	static const struct scene s = { .name = "interface-e-forks", .period = 8333333, .ui = 1500000, .render = 2500000, .frames = 60 };
	volatile long count[2] = { 0 };
	pthread_t id;

	forking = 1;
	pthread_create(&id, NULL, forks_main, (void *)count);
	run_scene(&s, 7, "");
	forking = 0;
	pthread_join(id, NULL);
	CHECK("fork-e-exec-mantem-a-prioridade", count[0] > 20 && !count[1], "%ld processos, %ld com outra", count[0], count[1]);
}
