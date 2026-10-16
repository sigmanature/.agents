// SPDX-License-Identifier: GPL-2.0
/*
 * migref - migration refcheck failure ring + extra-reference attribution
 * (order-0 only, diagnostic build).
 */
#include <linux/debugfs.h>
#include <linux/fs.h>
#include <linux/hash.h>
#include <linux/init.h>
#include <linux/kdev_t.h>
#include <linux/kfifo.h>
#include <linux/ktime.h>
#include <linux/migref.h>
#include <linux/mm.h>
#include <linux/pagemap.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/string.h>
#include <linux/uaccess.h>
#include <linux/vmalloc.h>
#include <linux/wait.h>

#define MIGREF_RING_SIZE	(128UL << 20)	/* ~160万条记录 */
#define MIGREF_LINE_MAX		224
#define MIGREF_DUMP_BATCH	8
#define MIGREF_WATCH_SLOTS	(1U << 20)
#define MIGREF_WATCH_PROBE	8

struct migref_rec {
	u64 ts_ns;
	u64 pfn;
	u64 flags;
	u64 private;
	u64 ino;
	u32 magic;
	u32 dev;
	s32 ref;
	s32 expected;
	s32 mapcount;
	s32 delta;
	u16 order;
	u16 mode;
	u16 hits[MIGREF_NR_SITES];
	u32 fails;
};

struct migref_watch_slot {
	u64 pfn;
	u32 fails;
	u16 hits[MIGREF_NR_SITES];
	u16 pad;
};

static struct kfifo migref_ring;
static void *migref_ring_buf;
static struct migref_watch_slot *migref_watch_tab;
static DEFINE_SPINLOCK(migref_lock);
static DECLARE_WAIT_QUEUE_HEAD(migref_wait);
static unsigned int migref_watch_next;
static u64 migref_watch_used;
static u64 migref_watch_evicted;
static u64 migref_events;
static u64 migref_dropped;
static bool migref_ready;
static struct dentry *migref_dir;

DEFINE_STATIC_KEY_FALSE(migref_enabled);

/* caller must hold migref_lock */
static struct migref_watch_slot *migref_slot(u64 pfn, bool create)
{
	unsigned int h = hash_64(pfn, 32) & (MIGREF_WATCH_SLOTS - 1);
	unsigned int i;

	for (i = 0; i < MIGREF_WATCH_PROBE; i++) {
		struct migref_watch_slot *s = &migref_watch_tab[h];

		if (s->pfn == pfn)
			return s;
		if (!s->pfn && create) {
			s->pfn = pfn;
			migref_watch_used++;
			return s;
		}
		h = (h + 1) & (MIGREF_WATCH_SLOTS - 1);
	}

	if (create) {
		struct migref_watch_slot *s;

		s = &migref_watch_tab[migref_watch_next++ &
				     (MIGREF_WATCH_SLOTS - 1)];
		memset(s, 0, sizeof(*s));
		s->pfn = pfn;
		migref_watch_evicted++;
		return s;
	}
	return NULL;
}

void __migref_touch(struct folio *folio, enum migref_site site)
{
	struct migref_watch_slot *s;
	unsigned long flags;
	u64 pfn;

	if (folio_order(folio) != 0)		/* 只看0阶 */
		return;

	pfn = folio_pfn(folio);
	spin_lock_irqsave(&migref_lock, flags);
	s = migref_slot(pfn, true);
	if (s && s->hits[site] != 0xFFFF)
		s->hits[site]++;
	spin_unlock_irqrestore(&migref_lock, flags);
}

void migref_fail(struct folio *folio, int expected, int mode)
{
	struct migref_watch_slot *s;
	struct address_space *mapping;
	struct migref_rec r;
	unsigned long flags;
	u64 pfn;

	if (!static_branch_unlikely(&migref_enabled) || !READ_ONCE(migref_ready))
		return;

	pfn = folio_pfn(folio);
	mapping = folio_mapping(folio);
	memset(&r, 0, sizeof(r));
	r.ts_ns = ktime_get_ns();
	r.pfn = pfn;
	r.flags = folio->flags.f;
	r.private = (u64)folio->private;
	r.ref = folio_ref_count(folio);
	r.expected = expected;
	r.mapcount = folio_mapcount(folio);
	r.delta = r.ref - expected;
	r.order = folio_order(folio);
	r.mode = mode;
	if (mapping) {
		struct inode *inode = mapping->host;
		struct super_block *sb = inode ? inode->i_sb : NULL;

		r.magic = sb ? sb->s_magic : 0;
		r.dev = sb ? new_encode_dev(sb->s_dev) : 0;
		r.ino = inode ? inode->i_ino : 0;
	}

	spin_lock_irqsave(&migref_lock, flags);
	if (r.order == 0 && r.delta > 0) {
		s = migref_slot(pfn, true);
		if (s)
			s->fails++;
	} else {
		s = migref_slot(pfn, false);
	}
	if (s) {
		r.fails = s->fails;
		memcpy(r.hits, s->hits, sizeof(r.hits));
	}
	if (kfifo_in(&migref_ring, &r, sizeof(r)))
		migref_events++;
	else
		migref_dropped++;
	spin_unlock_irqrestore(&migref_lock, flags);

	wake_up_interruptible(&migref_wait);
}

static int migref_format(char *buf, size_t size, const struct migref_rec *r)
{
	return scnprintf(buf, size,
		"M pfn=0x%llx ref=%d exp=%d delta=%d ord=%u map=%d f=0x%llx priv=0x%llx ino=%llu dev=%u mag=0x%x hits=%u,%u,%u fails=%u mode=%u t=%llu\n",
		(unsigned long long)r->pfn, r->ref, r->expected, r->delta,
		r->order, r->mapcount, (unsigned long long)r->flags,
		(unsigned long long)r->private, (unsigned long long)r->ino,
		r->dev, r->magic, r->hits[0], r->hits[1], r->hits[2],
		r->fails, r->mode, (unsigned long long)r->ts_ns);
}

static ssize_t migref_events_read(struct file *file, char __user *ubuf,
				  size_t len, loff_t *ppos)
{
	struct migref_rec recs[MIGREF_DUMP_BATCH];
	size_t kbuf_sz, n = 0;
	unsigned long flags;
	unsigned int nr, max, i;
	char *kbuf;

	kbuf_sz = min_t(size_t, len, PAGE_SIZE);
	if (kbuf_sz < MIGREF_LINE_MAX)
		return -EINVAL;
	max = min_t(unsigned int, MIGREF_DUMP_BATCH, kbuf_sz / MIGREF_LINE_MAX);
	kbuf = kmalloc(kbuf_sz, GFP_KERNEL);
	if (!kbuf)
		return -ENOMEM;

	for (;;) {
		int ret;

		spin_lock_irqsave(&migref_lock, flags);
		for (nr = 0; nr < max; nr++)
			if (!kfifo_out(&migref_ring, &recs[nr],
				       sizeof(recs[nr])))
				break;
		spin_unlock_irqrestore(&migref_lock, flags);

		if (!nr) {
			if (n)
				break;
			if (file->f_flags & O_NONBLOCK) {
				n = -EAGAIN;
				break;
			}
			ret = wait_event_interruptible(migref_wait,
					!kfifo_is_empty(&migref_ring));
			if (ret) {
				n = ret;
				break;
			}
			continue;
		}

		for (i = 0; i < nr; i++) {
			size_t room = kbuf_sz - n;
			int l = migref_format(kbuf + n, room, &recs[i]);

			n += min_t(size_t, (size_t)l, room);
		}
		if (copy_to_user(ubuf, kbuf, n)) {
			n = -EFAULT;
			break;
		}
		break;
	}

	kfree(kbuf);
	return n;
}

static int migref_watch_show(struct seq_file *m, void *v)
{
	unsigned int i;

	seq_puts(m, "# hits: private,lru_batch,readahead\n");
	for (i = 0; i < MIGREF_WATCH_SLOTS; i++) {
		struct migref_watch_slot *s = &migref_watch_tab[i];

		if (!s->pfn)
			continue;
		seq_printf(m, "W pfn=0x%llx fails=%u hits=%u,%u,%u\n",
			   (unsigned long long)s->pfn, s->fails,
			   s->hits[0], s->hits[1], s->hits[2]);
	}
	return 0;
}

static int migref_status_show(struct seq_file *m, void *v)
{
	seq_printf(m,
		   "ready=%d enabled=%d events=%llu dropped=%llu ring_len=%u watch_slots=%u watch_used=%llu watch_evicted=%llu\n",
		   READ_ONCE(migref_ready),
		   static_branch_unlikely(&migref_enabled) ? 1 : 0,
		   (unsigned long long)READ_ONCE(migref_events),
		   (unsigned long long)READ_ONCE(migref_dropped),
		   kfifo_len(&migref_ring), MIGREF_WATCH_SLOTS,
		   (unsigned long long)READ_ONCE(migref_watch_used),
		   (unsigned long long)READ_ONCE(migref_watch_evicted));
	return 0;
}

static ssize_t migref_enabled_write(struct file *file,
				    const char __user *ubuf,
				    size_t len, loff_t *ppos)
{
	char c;

	if (len < 1 || get_user(c, ubuf))
		return -EINVAL;
	if (c == '1')
		static_branch_enable(&migref_enabled);
	else if (c == '0')
		static_branch_disable(&migref_enabled);
	else
		return -EINVAL;
	return len;
}

static ssize_t migref_enabled_read(struct file *file, char __user *ubuf,
				   size_t len, loff_t *ppos)
{
	char buf[4];
	int n = scnprintf(buf, sizeof(buf), "%d\n",
			  static_branch_unlikely(&migref_enabled) ? 1 : 0);

	return simple_read_from_buffer(ubuf, len, ppos, buf, n);
}

static ssize_t migref_reset_write(struct file *file, const char __user *ubuf,
				  size_t len, loff_t *ppos)
{
	unsigned long flags;

	spin_lock_irqsave(&migref_lock, flags);
	kfifo_reset(&migref_ring);
	memset(migref_watch_tab, 0,
	       (size_t)MIGREF_WATCH_SLOTS * sizeof(*migref_watch_tab));
	migref_watch_next = 0;
	migref_watch_used = 0;
	migref_watch_evicted = 0;
	migref_events = 0;
	migref_dropped = 0;
	spin_unlock_irqrestore(&migref_lock, flags);
	return len;
}

static int migref_watch_open(struct inode *inode, struct file *file)
{
	return single_open(file, migref_watch_show, NULL);
}

static int migref_status_open(struct inode *inode, struct file *file)
{
	return single_open(file, migref_status_show, NULL);
}

static const struct file_operations migref_enabled_fops = {
	.read = migref_enabled_read,
	.write = migref_enabled_write,
	.llseek = noop_llseek,
};
static const struct file_operations migref_events_fops = {
	.read = migref_events_read,
	.llseek = noop_llseek,
};
static const struct file_operations migref_watch_fops = {
	.open = migref_watch_open,
	.read = seq_read,
	.llseek = seq_lseek,
	.release = single_release,
};
static const struct file_operations migref_reset_fops = {
	.write = migref_reset_write,
	.llseek = noop_llseek,
};
static const struct file_operations migref_status_fops = {
	.open = migref_status_open,
	.read = seq_read,
	.llseek = seq_lseek,
	.release = single_release,
};

static int __init migref_init(void)
{
	migref_ring_buf = vmalloc(MIGREF_RING_SIZE);
	migref_watch_tab = vzalloc((size_t)MIGREF_WATCH_SLOTS *
				   sizeof(*migref_watch_tab));
	if (!migref_ring_buf || !migref_watch_tab) {
		pr_warn("migref: init failed: no memory\n");
		return -ENOMEM;
	}
	kfifo_init(&migref_ring, migref_ring_buf, MIGREF_RING_SIZE);

	migref_dir = debugfs_create_dir("migref", NULL);
	debugfs_create_file("enabled", 0600, migref_dir, NULL,
			    &migref_enabled_fops);
	debugfs_create_file("events", 0400, migref_dir, NULL,
			    &migref_events_fops);
	debugfs_create_file("watch", 0400, migref_dir, NULL,
			    &migref_watch_fops);
	debugfs_create_file("reset", 0200, migref_dir, NULL,
			    &migref_reset_fops);
	debugfs_create_file("status", 0400, migref_dir, NULL,
			    &migref_status_fops);

	WRITE_ONCE(migref_ready, true);
	return 0;
}
late_initcall(migref_init);
