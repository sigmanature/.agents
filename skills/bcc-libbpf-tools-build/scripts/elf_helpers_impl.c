/*
 * Implement open_elf/close_elf/open_elf_by_fd with libelf for host builds.
 *
 * This replaces elf_stub.c from AOSP, which returns NULL and breaks
 * symbol resolution.
 *
 * build_bcc_tools.sh automatically links this into each tool.
 */
#include <fcntl.h>
#include <unistd.h>
#include <libelf.h>

#include "uprobe_helpers.h"

Elf *open_elf_by_fd(int fd)
{
	if (elf_version(EV_CURRENT) == EV_NONE)
		return NULL;
	return elf_begin(fd, ELF_C_READ, NULL);
}

Elf *open_elf(const char *path, int *fd_close)
{
	Elf *e;
	int fd;

	if (fd_close)
		*fd_close = -1;
	fd = open(path, O_RDONLY);
	if (fd < 0)
		return NULL;
	if (elf_version(EV_CURRENT) == EV_NONE) {
		close(fd);
		return NULL;
	}
	e = elf_begin(fd, ELF_C_READ, NULL);
	if (!e) {
		close(fd);
		return NULL;
	}
	if (fd_close)
		*fd_close = fd;
	return e;
}

void close_elf(Elf *e, int fd_close)
{
	if (e)
		elf_end(e);
	if (fd_close >= 0)
		close(fd_close);
}
