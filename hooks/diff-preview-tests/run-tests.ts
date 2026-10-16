import { mkdirSync, writeFileSync, readFileSync, rmSync, statSync, readdirSync } from "node:fs"
import { createRequire } from "node:module"
import { randomBytes } from "node:crypto"
import path from "node:path"
import { spawnSync } from "node:child_process"
import { fileURLToPath } from "node:url"

const require = createRequire("/home/nzzhao/.config/opencode/package.json")
const requireOpenCode = createRequire("/home/nzzhao/.config/opencode/package.json")
const fc = requireOpenCode("fast-check")

const PLUGIN = "/home/nzzhao/.config/opencode/plugins/diff-preview/index.ts"
const TEST_DIR = path.dirname(fileURLToPath(import.meta.url))
const CASES = path.join(TEST_DIR, ".run", "cases")
const TMPDIR_UNDER_TEST = "/home/nzzhao/.opencode/diff-preview"
const SELF_LOG = path.join(TEST_DIR, ".run", "test.log")

function selfLog(line: string) {
	console.log(line)
	// keep a file copy for later inspection
	try {
		require("node:fs").appendFileSync(SELF_LOG, line + "\n")
	} catch {}
}

function esc(s: string) {
	return JSON.stringify(s.length > 60 ? s.slice(0, 60) + "…" : s)
}

const main = async () => {
	const { DiffPreviewPlugin } = (await import(PLUGIN)) as any
	const plugin = await DiffPreviewPlugin()
	const toolDef = plugin.tool.diff_preview
	const call = (args: any) => toolDef.execute(args)

	rmSync(CASES, { recursive: true, force: true })
	mkdirSync(CASES, { recursive: true })
	rmSync(SELF_LOG, { force: true })

	let pass = 0
	let fail = 0
	const failures: string[] = []

	const check = (name: string, cond: boolean, detail?: string) => {
		if (cond) {
			pass++
			selfLog(`  PASS ${name}${detail ? " " + detail : ""}`)
		} else {
			fail++
			failures.push(`${name}${detail ? " :: " + detail : ""}`)
			selfLog(`  FAIL ${name}${detail ? " " + detail : ""}`)
		}
	}

	const toLf = (s: string) => s.replace(/\r\n|\r/g, "\n")
	const w = (name: string, content: string) => {
		const p = path.join(CASES, name)
		writeFileSync(p, content, "utf-8")
		return p
	}

	const section = (t: string) => selfLog(`\n=== ${t} ===`)

	// ---------- 1. LF basics ----------
	section("1. LF basic / head / tail / whole-file")
	{
		const p = w("a.lf.txt", "line1\nline2\nline3\nline4\n")
		const r = await call({ path: p, old_text: "line2\nline3", new_text: "X\nY", no_open: true })
		check("lf-mid", r.metadata.ok === true, JSON.stringify(r.metadata))
		if (r.metadata.ok) {
			const got = readFileSync(r.metadata.tmp, "utf-8")
			check("lf-mid-content", got === "line1\nX\nY\nline4\n", esc(got))
			check("lf-mid-ext-kept", r.metadata.tmp.endsWith(".preview-" + "" + ".txt") || r.metadata.tmp.includes(".preview-") && r.metadata.tmp.endsWith(".txt"))
		}
		const r2 = await call({ path: p, old_text: "line1", new_text: "HEAD", no_open: true })
		check("lf-head", r2.metadata.ok && readFileSync(r2.metadata.tmp, "utf-8").startsWith("HEAD\n"))
		const r3 = await call({ path: p, old_text: "line4\n", new_text: "TAIL\n", no_open: true })
		check("lf-tail", r3.metadata.ok && readFileSync(r3.metadata.tmp, "utf-8").endsWith("TAIL\n"))
		const r4 = await call({ path: p, old_text: "line1\nline2\nline3\nline4\n", new_text: "ALL", no_open: true })
		check("lf-whole", r4.metadata.ok && readFileSync(r4.metadata.tmp, "utf-8") === "ALL")
		const r5 = await call({ path: p, old_text: "line5\ndefinitely-not-here-9f", new_text: "z", no_open: true })
		check("lf-not-found", r5.metadata.ok === false && String(r5.output).includes("not found"), String(r5.output).slice(0, 100))
		const r6 = await call({ path: p, old_text: "line2", new_text: "line2", no_open: true })
		check("lf-noop", r6.metadata.ok && readFileSync(r6.metadata.tmp, "utf-8") === "line1\nline2\nline3\nline4\n")
	}

	// ---------- 2. CRLF ----------
	section("2. CRLF (old_text from LF / from CRLF, new_text with mixed EOL)")
	{
		const p = w("b.crlf.txt", "a\r\nb\r\nc\r\n")
		const r1 = await call({ path: p, old_text: "b", new_text: "B", no_open: true })
		check("crlf-lf-old", r1.metadata.ok, JSON.stringify(r1.output))
		if (r1.metadata.ok) check("crlf-lf-old-content", readFileSync(r1.metadata.tmp, "utf-8") === "a\r\nB\r\nc\r\n", esc(readFileSync(r1.metadata.tmp, "utf-8")))
		const r2 = await call({ path: p, old_text: "b\r\nc", new_text: "X\r\nY", no_open: true })
		check("crlf-crlf-old", r2.metadata.ok, JSON.stringify(r2.output))
		if (r2.metadata.ok) check("crlf-crlf-old-content", readFileSync(r2.metadata.tmp, "utf-8") === "a\r\nX\r\nY\r\n", esc(readFileSync(r2.metadata.tmp, "utf-8")))
		const r3 = await call({ path: p, old_text: "a\r\nb", new_text: "m\nn", no_open: true })
		check("crlf-newtext-lf", r3.metadata.ok, JSON.stringify(r3.output))
		if (r3.metadata.ok) check("crlf-newtext-lf-content", readFileSync(r3.metadata.tmp, "utf-8") === "m\r\nn\r\nc\r\n", esc(readFileSync(r3.metadata.tmp, "utf-8")))
		const r4 = await call({ path: p, old_text: "c\r\n", new_text: "D\n", no_open: true })
		check("crlf-tail", r4.metadata.ok && readFileSync(r4.metadata.tmp, "utf-8").endsWith("D\r\n"))
	}

	// ---------- 3. mixed EOL + lone CR ----------
	section("3. mixed EOL & lone CR")
	{
		const p = w("c.mixed.txt", "p1\r\np2\np3\r\n")
		const r1 = await call({ path: p, old_text: "p2\np3", new_text: "q2\r\nq3", no_open: true })
		check("mixed-crlf-region", r1.metadata.ok, JSON.stringify(r1.output))
		if (r1.metadata.ok) check("mixed-crlf-region-content", toLf(readFileSync(r1.metadata.tmp, "utf-8")) === "p1\nq2\nq3\n")
		const r2 = await call({ path: p, old_text: "p1\r\np2", new_text: "s1\ns2", no_open: true })
		check("mixed-lf-region", r2.metadata.ok, JSON.stringify(r2.output))
		if (r2.metadata.ok) check("mixed-lf-region-content", toLf(readFileSync(r2.metadata.tmp, "utf-8")) === "s1\ns2\np3\n", esc(readFileSync(r2.metadata.tmp, "utf-8")))
		const cr = w("d.cr.txt", "o1\ro2\ro3\r")
		const r3 = await call({ path: cr, old_text: "o2\ro3\r", new_text: "n2\rn3\r", no_open: true })
		check("lone-cr", r3.metadata.ok, JSON.stringify(r3.output))
		if (r3.metadata.ok) check("lone-cr-content", readFileSync(r3.metadata.tmp, "utf-8") === "o1\rn2\rn3\r", esc(readFileSync(r3.metadata.tmp, "utf-8")))
		const r4 = await call({ path: cr, old_text: "o2\no3", new_text: "n2\nn3", no_open: true })
		check("lone-cr-lf-old", r4.metadata.ok && toLf(readFileSync(r4.metadata.tmp, "utf-8")) === "o1\nn2\nn3\n")
	}

	// ---------- 4. unicode ----------
	section("4. unicode / emoji / CJK")
	{
		const p = w("e.uni.txt", "头行\n中间😀emoji行\n尾行\n")
		const r = await call({ path: p, old_text: "中间😀emoji行", new_text: "换了🤔脸", no_open: true })
		check("uni-basic", r.metadata.ok && readFileSync(r.metadata.tmp, "utf-8") === "头行\n换了🤔脸\n尾行\n", esc(r.output || ""))
		const r2 = await call({ path: p, old_text: "unrelated-中日文行\n", new_text: "x", no_open: true })
		check("uni-notfound", r2.metadata.ok === false && String(r2.output).includes("not found"))
		const p2 = w("e2.uni.txt", '中"文\'\\$`字\n')
		const r3 = await call({ path: p2, old_text: '中"文\'\\$`字', new_text: "ok", no_open: true })
		check("uni-quotes-path-content", r3.metadata.ok)
	}

	// ---------- 5. empty / tiny / repeat ----------
	section("5. empty file, tiny file, repeated block")
	{
		const p = w("f.empty.txt", "")
		const r = await call({ path: p, old_text: "abc", new_text: "x", no_open: true })
		check("empty-not-found", r.metadata.ok === false && String(r.output).includes("not found"))
		const p2 = w("g.tiny.txt", "a")
		const r2 = await call({ path: p2, old_text: "a", new_text: "b", no_open: true })
		check("tiny-single-char", r2.metadata.ok && readFileSync(r2.metadata.tmp, "utf-8") === "b")
		const p3 = w("h.repeat.txt", "AB\nAB\nAB\n")
		const r3 = await call({ path: p3, old_text: "AB\nAB", new_text: "ZZ", no_open: true })
		check("repeat-multiple", r3.metadata.ok === false && (String(r3.output).includes("more than once") || String(r3.output).includes("multiple times")),
			String(r3.output).slice(0, 140))
		const r4 = await call({ path: p3, old_text: "AB\nAB", new_text: "ZZ", no_open: false })
		check("repeat-multiple-noread", r4.metadata.ok === false)
	}

	// ---------- 6. tags ----------
	section("6. tag sanitization")
	{
		const p = w("i.tag.txt", "hello\n")
		const t1 = await call({ path: p, old_text: "hello", new_text: "bye", tag: "my tag/one", no_open: true })
		check("tag-space-slash", t1.metadata.ok && path.basename(t1.metadata.tmp).includes("my-tag-one"), esc(t1.metadata.tmp))
		const t2 = await call({ path: p, old_text: "hello", new_text: "bye", tag: "中文标签", no_open: true })
		check("tag-cjk", t2.metadata.ok && path.basename(t2.metadata.tmp).includes("中文标签"), esc(t2.metadata.tmp))
		const t3 = await call({ path: p, old_text: "hello", new_text: "bye", tag: "", no_open: true })
		check("tag-empty", t3.metadata.ok)
		const t4 = await call({ path: p, old_text: "hello", new_text: "bye", tag: "x".repeat(80), no_open: true })
		check("tag-long", t4.metadata.ok && Buffer.byteLength(path.basename(t4.metadata.tmp), "utf-8") <= 255, esc(t4.metadata.tmp))
		const t5 = await call({ path: p, old_text: "hello", new_text: "bye", tag: "中".repeat(60), no_open: true })
		check("tag-long-cjk-bytes", t5.metadata.ok && Buffer.byteLength(path.basename(t5.metadata.tmp), "utf-8") <= 255, esc(t5.metadata.tmp))
	}

	// ---------- 7. BOM ----------
	section("7. BOM")
	{
		const p = w("j.bom.txt", "\uFEFFhdr\nbody\n")
		const r1 = await call({ path: p, old_text: "hdr\nbody", new_text: "NOBOM", no_open: true })
		check("bom-old-nobom", r1.metadata.ok && toLf(readFileSync(r1.metadata.tmp, "utf-8")) === "\uFEFFNOBOM\n", JSON.stringify(r1.output))
		const r2 = await call({ path: p, old_text: "\uFEFFhdr", new_text: "\uFEFFh", no_open: true })
		check("bom-old-bom", r2.metadata.ok && readFileSync(r2.metadata.tmp, "utf-8") === "\uFEFFh\nbody\n", JSON.stringify(r2.output))
	}

	// ---------- 8. arg validation ----------
	section("8. arg validation & paths")
	{
		const p = w("k.valid.txt", "abc\n")
		const r1 = await call({ path: p, old_text: "", new_text: "x", no_open: true })
		check("old-empty", r1.metadata.ok === false)
		const r2 = await call({ path: p, old_text: "abc", new_text: "", no_open: true })
		check("new-empty-ok", r2.metadata.ok === true && readFileSync(r2.metadata.tmp, "utf-8") === "\n")
		const r3 = await call({ path: "relative/file.txt", old_text: "a", new_text: "b", no_open: true })
		check("relative-path", r3.metadata.ok === false && String(r3.output).includes("absolute"), String(r3.output).slice(0, 100))
		const r4 = await call({ path: "/nonexistent/path/xyz.txt", old_text: "a", new_text: "b", no_open: true })
		check("enoent", r4.metadata.ok === false && String(r4.output).includes("not found"), String(r4.output).slice(0, 100))
		const r5 = await call({ path: CASES, old_text: "a", new_text: "b", no_open: true })
		check("eisdir", r5.metadata.ok === false, String(r5.output).slice(0, 100))
	}

	// ---------- 9. spawn paths ----------
	section("9. spawn success / failure (no-open variants + PATH sandbox)")
	{
		const p = w("l.spawn.txt", "abc\n")
		// spawn error: code not found
		const savedPath = process.env.PATH
		let r1: any = null
		try {
			process.env.PATH = "/nonexistent-dir"
			r1 = await call({ path: p, old_text: "abc", new_text: "xyz", no_open: false })
		} finally {
			process.env.PATH = savedPath
		}
		check("spawn-code-missing", r1 !== null && r1.metadata.ok === false && String(r1.output).includes("failed to launch"), r1 && String(r1.output).slice(0, 120))
		// real open (opt-in, opens one VS Code window)
		if (process.env.OPEN_REAL === "1") {
			const r2 = await call({ path: p, old_text: "abc", new_text: "xyz", no_open: false, tag: "real-open-test" })
			check("spawn-real-open", r2.metadata.ok === true && r2.metadata.opened === true, JSON.stringify(r2.metadata))
		} else {
			selfLog("  SKIP spawn-real-open (set OPEN_REAL=1 to run)")
		}
	}

	// ---------- 10. large blocks ----------
	section("10. large block diffs (big single + repeated)")
	{
		const big = "abcdefghijklmnopqrstuvwxyz0123456789\n"
		// unique anchored marker so the big block appears exactly once
		const markerA = "####MARKER-UNIQUE-A-9f2d####\n"
		const bodyA = markerA + big.repeat(100_000) // ~3.7MB
		const p = w("m.big.txt", bodyA + "tail-marker\n")
		const blockOld = markerA + big.repeat(1000)
		const t0 = Date.now()
		const r1 = await call({ path: p, old_text: blockOld, new_text: "REPLACED-BLOCK\n", no_open: true })
		check("big-single", r1.metadata.ok === true, `${JSON.stringify(r1.output)} tookMs=${Date.now() - t0}`)
		if (r1.metadata.ok) {
			const got = readFileSync(r1.metadata.tmp, "utf-8")
			check("big-single-content", got === "REPLACED-BLOCK\n" + big.repeat(100_000 - 1000) + "tail-marker\n", "length=" + got.length)
		}
		// 30 consecutive diffs on a 1MB file (large continuous diff use-case)
		const markers = Array.from({ length: 30 }, (_, i) => `ANCHOR-${i}-x7b1:\n`)
		const fileParts = markers.map((m) => m + big.repeat(700))
		const p2 = w("m.med.txt", fileParts.join(""))
		const times: number[] = []
		{
			let okCount = 0
			for (let i = 0; i < 30; i++) {
				const ti = Date.now()
				const rr = await call({
					path: p2,
					old_text: markers[i],
					new_text: `changed-${i}\n`,
					no_open: true,
					tag: "seq",
				})
				times.push(Date.now() - ti)
				if (rr.metadata.ok) okCount++
			}
			check("big-consecutive-30", okCount === 30, `${okCount}/30`)
			const avg = times.reduce((a, b) => a + b, 0) / times.length
			const max = Math.max(...times)
			selfLog(`  perf: avg=${avg.toFixed(1)}ms max=${max}ms`)
			check("big-consecutive-perf", avg < 800 && max < 3000, `avg=${avg.toFixed(1)}ms max=${max}ms`)
		}
		// 50MB single shot
		if (process.env.BIG100 === "1") {
			const huge = big.repeat(1_400_000) // ~52MB
			const p3 = w("m.huge.txt", "UUIDHUGE-1\n" + huge + "UUIDHUGE-2\n")
			const t1 = Date.now()
			const rh = await call({ path: p3, old_text: "UUIDHUGE-1\n" + big, new_text: "HUGE\n", no_open: true })
			check("huge-50MB", rh.metadata.ok === true, `took=${Date.now() - t1}ms`)
		} else {
			selfLog("  SKIP huge-50MB (set BIG100=1 to run)")
		}
	}

	// ---------- 11. concurrent same-ms uniqueness ----------
	section("11. same-ms call uniqueness")
	{
		const p = w("n.uniq.txt", "abc\n")
		const rs = await Promise.all([
			call({ path: p, old_text: "abc", new_text: "1", no_open: true }),
			call({ path: p, old_text: "abc", new_text: "2", no_open: true }),
		])
		check("same-ms-distinct", rs.every((r: any) => r.metadata.ok) && rs[0].metadata.tmp !== rs[1].metadata.tmp,
			`${rs[0].metadata.tmp} vs ${rs[1].metadata.tmp}`)
	}

	// ---------- 12. long name file ----------
	section("12. long filename")
	{
		const longName = "x".repeat(180) + ".ts"
		const p = path.join(CASES, longName)
		writeFileSync(p, "z\n", "utf-8")
		const r = await call({ path: p, old_text: "z", new_text: "y", no_open: true })
		check("long-name-write", r.metadata.ok === true, esc(String(r.output)))
		if (r.metadata.ok) {
			check("long-name-len", path.basename(r.metadata.tmp).length < 255)
			check("long-name-eol", path.basename(r.metadata.tmp).endsWith(".ts"))
		}
	}

	// ---------- 13. fast-check property tests ----------
	section("13. fast-check property: random EOL files & random blocks")
	{
		const eolPool = ["\n", "\r\n", "\r"]
		const charPool = "abcdefgXYZ 123\t中文字!@#"
		let runs = 0
		const prop = fc.asyncProperty(
			fc.array(fc.array(fc.constantFrom(...charPool.split("")), { minLength: 0, maxLength: 6 }), { minLength: 1, maxLength: 6 }),
			fc.array(fc.integer({ min: 0, max: 2 }), { minLength: 1, maxLength: 6 }),
			fc.tuple(fc.integer({ min: 0, max: 10000 }), fc.integer({ min: 0, max: 10000 })),
			async (lines, eolIdx, [pa, pb]) => {
				let file = ""
				lines.forEach((ln, i) => {
					file += ln.join("")
					file += eolPool[eolIdx[i % eolIdx.length]]
				})
				const stdFile = toLf(file)
				if (stdFile.length === 0) return
				const p = path.join(CASES, "prop-file.txt")
				writeFileSync(p, file, "utf-8")
				const a = Math.min(stdFile.length - 1, Math.floor((pa / 10000) * stdFile.length))
				const b = Math.min(stdFile.length, a + 1 + Math.floor((pb / 10000) * 30))
				if (stdFile.length === 0 || a >= b) return
				const oldStd = stdFile.slice(a, b)
				const r = await call({ path: p, old_text: oldStd, new_text: "NEW", no_open: true })
				if (r.metadata.ok) {
					const got = toLf(readFileSync(r.metadata.tmp, "utf-8"))
					const expect = stdFile.slice(0, a) + "NEW" + stdFile.slice(b)
					if (got !== expect) {
						throw new Error(`content mismatch\nfile=${esc(file)}\nold=${esc(oldStd)}\ngot=${esc(got)}\nexpect=${esc(expect)}`)
					}
				} else if (/occurs multiple times/i.test(String(r.output))) {
					// legitimate rejection: random slice happens to repeat in file
				} else {
					throw new Error(`unexpected failure: ${String(r.output)} (old=${esc(oldStd)}, file=${esc(file.slice(0, 200))})`)
				}
				runs++
			},
		)
		try {
			await fc.assert(prop, { numRuns: 300, seed: 987654321 })
			check("prop-random-eol-300", true, `${runs} runs`)
		} catch (e) {
			check("prop-random-eol-300", false, String(e).slice(0, 400) + ` (${runs} runs done)`)
		}
	}

	section("13c. near-miss rejection + CRLF-copy success")
	{
		const p = w("prop-neg.txt", "target line alpha\nbeta gamma\ndelta\n")
		let rejected = 0
		const nearMisses = ["targe line alpha\n", "target line alpha\u00a0\n", "target line alpha\nbeta gammaz\n", "\ntarget line alpha\n", "target line alpha\nbeta\ngamma\n"]
		for (const near of nearMisses) {
			const r = await call({ path: p, old_text: near, new_text: "x", no_open: true })
			if (r.metadata.ok === false && String(r.output).includes("not found")) rejected++
		}
		check("prop-near-miss-5", rejected === 5, `${rejected}/5`)
		// a CRLF copy of the line must SUCCEED (EOL normalization, former bug)
		const r = await call({ path: p, old_text: "target line alpha\r\nbeta gamma", new_text: "Z", no_open: true })
		check("crlf-copy-into-lf-succeeds", r.metadata.ok === true, JSON.stringify(r.output))
		if (r.metadata.ok) check("crlf-copy-content", readFileSync(r.metadata.tmp, "utf-8") === "Z\ndelta\n")
	}

	// ---------- 14. tmp cleanup ----------
	section("14. cleanup (old tmp files)")
	{
		// touch an old file 8 days back manually
		const oldP = path.join(TMPDIR_UNDER_TEST, "TEST-OLD-old-file.preview-1")
		mkdirSync(TMPDIR_UNDER_TEST, { recursive: true })
		writeFileSync(oldP, "old", "utf-8")
		const oldT = Date.now() - 8 * 24 * 3600 * 1000
		require("node:fs").utimesSync(oldP, new Date(oldT), new Date(oldT))
		const p = w("o.clean.txt", "abc\n")
		const r = await call({ path: p, old_text: "abc", new_text: "def", no_open: true })
		check("cleanup-removed-old", !readdirSync(TMPDIR_UNDER_TEST).includes("TEST-OLD-old-file.preview-1"), JSON.stringify(r.output))
	}

	// ---------- 15. CLI file mode ----------
	section("15. CLI file mode (node --experimental-strip-types)")
	{
		const cli = (...args: string[]) =>
			spawnSync(process.execPath, ["--experimental-strip-types", PLUGIN, ...args], { encoding: "utf-8" })
		const p = w("cli1.txt", "l1\nl2\nl3\n")
		const oldF = w("cli1.old", "l2\n")
		const newF = w("cli1.new", "L2\nL2b\n")
		const r = cli("--path", p, "--old-file", oldF, "--new-file", newF, "--tag", "cli-mode", "--no-open")
		check("cli-file-ok", r.status === 0, `status=${r.status} stderr=${String(r.stderr).slice(0, 150)}`)
		const m = String(r.stdout).match(/tmp=(\S+)/)
		check("cli-file-tmp-line", !!m, String(r.stdout).slice(0, 150))
		if (m) {
			check("cli-file-content", readFileSync(m[1], "utf-8") === "l1\nL2\nL2b\nl3\n", esc(readFileSync(m[1], "utf-8")))
			check("cli-file-tag", path.basename(m[1]).includes("cli-mode"), esc(m[1]))
		}
		const r2 = cli("--path", p, "--old", "l1", "--new", "L1", "--no-open")
		check("cli-file-literal-ok", r2.status === 0 && String(r2.stdout).includes("tmp="), `status=${r2.status}`)
		const r3 = cli("--path", p, "--old", "l1", "--new", "x", "--no-open", "--bogus")
		check("cli-unknown-flag-exit2", r3.status === 2, `status=${r3.status}`)
		const r4 = cli("--path", "/nonexistent/path/cli-none.txt", "--old", "a", "--new", "b", "--no-open")
		check("cli-notfound-exit1", r4.status === 1 && String(r4.stdout).includes("not found"), `status=${r4.status}`)
		const r5 = cli("--help")
		check("cli-help-exit0", r5.status === 0 && String(r5.stdout).includes("commit mode"), `status=${r5.status}`)
		const r6 = cli("--path", p, "--old", "l1")
		check("cli-missing-new-exit2", r6.status === 2, `status=${r6.status}`)
	}

	// ---------- 16. CLI git commit mode ----------
	section("16. CLI commit mode (ref / message / regex, --max, errors)")
	{
		const cli = (...args: string[]) =>
			spawnSync(process.execPath, ["--experimental-strip-types", PLUGIN, ...args], { encoding: "utf-8" })
		const repo = path.join(CASES, "gitrepo")
		mkdirSync(repo, { recursive: true })
		const g = (...args: string[]) => spawnSync("git", ["-C", repo, ...args], { encoding: "utf-8" })
		g("init", "-q")
		g("config", "user.email", "t@t")
		g("config", "user.name", "t")
		g("config", "commit.gpgsign", "false")
		writeFileSync(path.join(repo, "foo.c"), "a1\na2\na3\n", "utf-8")
		writeFileSync(path.join(repo, "gone.txt"), "bye\n", "utf-8")
		g("add", "-A")
		g("commit", "-qm", "cmt: base commit")
		writeFileSync(path.join(repo, "foo.c"), "a1\nCHANGED\nA3\n", "utf-8")
		rmSync(path.join(repo, "gone.txt"))
		writeFileSync(path.join(repo, "new.txt"), "n1\n", "utf-8")
		g("add", "-A")
		g("commit", "-qm", "cmt: f2fs test message alpha")

		const r = cli("--commit", "HEAD", "--repo", repo, "--no-open")
		check("cli-commit-ref-ok", r.status === 0 && String(r.stdout).includes("resolved by ref"), `status=${r.status} ${String(r.stderr).slice(0, 100)}`)
		const pairRe = (name: string) => {
			// 文件名后跟 before/after 两行；两处都要求路径是绝对路径
			const re = new RegExp(`${name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\n\\s+before: (\\S+)\\n\\s+after:\\s+(\\S+)`)
			return String(r.stdout).match(re)
		}
		{
			const p1 = pairRe("foo.c")
			check("cli-commit-modified-pair", !!p1, String(r.stdout).slice(0, 300))
			if (p1) {
				check("cli-commit-before-content", readFileSync(p1[1], "utf-8") === "a1\na2\na3\n", esc(readFileSync(p1[1], "utf-8")))
				check("cli-commit-after-content", readFileSync(p1[2], "utf-8") === "a1\nCHANGED\nA3\n", esc(readFileSync(p1[2], "utf-8")))
			}
			const p2 = pairRe("new.txt")
			check("cli-commit-added-pair", !!p2, String(r.stdout).slice(0, 300))
			if (p2) {
				check("cli-commit-added-before-empty", readFileSync(p2[1], "utf-8") === "", esc(readFileSync(p2[1], "utf-8")))
				check("cli-commit-added-after-content", readFileSync(p2[2], "utf-8") === "n1\n", esc(readFileSync(p2[2], "utf-8")))
			}
			check("cli-commit-deleted-excluded", !String(r.stdout).includes("gone.txt"), String(r.stdout).slice(0, 300))
		}
		const rByMsg = cli("--commit", "f2fs test message alpha", "--repo", repo, "--no-open")
		check("cli-commit-message-ok", rByMsg.status === 0 && String(rByMsg.stdout).includes("resolved by message"), String(rByMsg.stdout).slice(0, 120))
		const rByRegex = cli("--commit", "f2fs.*alpha$", "--repo", repo, "--no-open")
		check("cli-commit-regex-ok", rByRegex.status === 0 && String(rByRegex.stdout).includes("resolved by regex"), String(rByRegex.stdout).slice(0, 120))
		const rMax = cli("--commit", "HEAD", "--repo", repo, "--no-open", "--max", "1")
		check("cli-commit-max", rMax.status === 0 && String(rMax.stdout).includes("files: 2 changed, 1 previewed, 1 not shown (--max)"), String(rMax.stdout).split("\n")[1])
		const rBad = cli("--commit", "zzz-no-such-commit-zzz", "--repo", repo, "--no-open")
		check("cli-commit-unresolved-exit1", rBad.status === 1 && String(rBad.stdout).includes("cannot resolve"), `status=${rBad.status}`)
		const rNoRepo = cli("--commit", "HEAD", "--repo", "/nonexistent/not-a-git-repo-dir", "--no-open")
		check("cli-commit-notrepo-exit1", rNoRepo.status === 1 && String(rNoRepo.stdout).includes("not a git repository"), `status=${rNoRepo.status}`)
		const rMixed = cli("--path", "/tmp/x", "--commit", "HEAD", "--no-open")
		check("cli-commit-mixed-exit2", rMixed.status === 2, `status=${rMixed.status}`)
	}

	// ---------- 17. diff-preview-hint hook ----------
	section("17. diff-preview-hint hook script")
	{
		const HOOK = path.resolve(TEST_DIR, "..", "diff-preview-hint", "hook.py")
		const STATE = path.join(TEST_DIR, ".run", "hint-state.json")
		rmSync(STATE, { force: true })
		const call = (tool: string, input: Record<string, unknown>, sessionID: string, rawInput?: string) =>
			spawnSync("python3", [HOOK], {
				input: rawInput ?? JSON.stringify({ hook: "tool.execute.before", tool, input, context: { sessionID } }),
				encoding: "utf-8",
				env: { ...process.env, DIFF_PREVIEW_HINT_STATE: STATE },
			})
		const h1 = call("edit", { filePath: "/x/y.c" }, "ses_hint_a")
		check("hook-hint-first", h1.status === 0 && String(h1.stdout).includes('"hint"'), `status=${h1.status} out=${String(h1.stdout).slice(0, 100)}`)
		{
			let obj: any = null
			try { obj = JSON.parse(String(h1.stdout)) } catch {}
			check("hook-protocol-shape", obj && obj.version === 1 && !("decision" in obj) && typeof obj.hint === "string" && obj.hint.includes("diff_preview"), esc(String(h1.stdout)))
		}
		const h2 = call("edit", { filePath: "/x/y.c" }, "ses_hint_a")
		check("hook-dedupe-same-file", h2.status === 0 && String(h2.stdout).trim() === "", `out=${String(h2.stdout).slice(0, 100)}`)
		const h3 = call("edit", { filePath: "/x/z.c" }, "ses_hint_a")
		check("hook-hint-other-file", String(h3.stdout).includes('"hint"'))
		const h4 = call("bash", { command: "ls" }, "ses_hint_a")
		check("hook-ignore-bash", String(h4.stdout).trim() === "")
		const missing = path.join(CASES, "hint-new-never-written.c")
		rmSync(missing, { force: true })
		const h5 = call("write", { filePath: missing, content: "x" }, "ses_hint_a")
		check("hook-skip-new-file-write", String(h5.stdout).trim() === "")
		const existing = w("hint-existing.txt", "old\n")
		const h6 = call("write", { filePath: existing, content: "new\n" }, "ses_hint_a")
		check("hook-hint-overwrite-write", String(h6.stdout).includes('"hint"'))
		const h7 = call("edit", {}, "ses_hint_a", "garbage-not-json")
		check("hook-garbage-input", h7.status === 0 && String(h7.stdout).trim() === "", `status=${h7.status}`)
		let capHints = 0
		for (let i = 0; i < 7; i++) {
			const hc = call("edit", { filePath: `/cap/f${i}` }, "ses_hint_cap")
			if (String(hc.stdout).includes('"hint"')) capHints++
		}
		check("hook-session-cap-5", capHints === 5, `${capHints}/7 hinted`)
	}

	section("SUMMARY")
	selfLog(`PASS=${pass} FAIL=${fail}`)
	if (fail > 0) selfLog("FAILURES:\n" + failures.join("\n"))
	process.exit(fail === 0 ? 0 : 1)
}

main().catch((e) => {
	console.error("harness crashed:", e)
	process.exit(2)
})
