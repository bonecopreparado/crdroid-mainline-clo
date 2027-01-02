/* SPDX-License-Identifier: Apache-2.0 */
/* O mínimo para conversar com /dev/binder sem a libbinder. Usado por init.c e cpu.c. */
#ifndef R8Q_VM_BINDER_H
#define R8Q_VM_BINDER_H

#include <errno.h>
#include <fcntl.h>
#include <linux/android/binder.h>
#include <linux/android/binderfs.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>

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

#endif
