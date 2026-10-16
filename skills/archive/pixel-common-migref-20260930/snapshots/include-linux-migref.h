/* SPDX-License-Identifier: GPL-2.0 */
#ifndef _LINUX_MIGREF_H
#define _LINUX_MIGREF_H

#include <linux/jump_label.h>
#include <linux/types.h>

enum migref_site {
	MIGREF_SITE_PRIVATE,
	MIGREF_SITE_LRU_BATCH,
	MIGREF_SITE_READAHEAD,
	MIGREF_NR_SITES,
};

struct folio;

extern struct static_key_false migref_enabled;

void __migref_touch(struct folio *folio, enum migref_site site);
void migref_fail(struct folio *folio, int expected, int mode);

#ifdef MODULE
#define migref_touch(folio, site)	do { } while (0)
#else
#define migref_touch(folio, site)					\
do {									\
	if (static_branch_unlikely(&migref_enabled))			\
		__migref_touch(folio, site);				\
} while (0)
#endif

#endif /* _LINUX_MIGREF_H */
