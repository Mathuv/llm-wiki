import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import wikiExtension, { completeArguments } from "../extensions/wiki.ts";

test("completes", () => {
	const wikis = ["personal", "work"];
	const values = (prefix) => completeArguments(prefix, wikis)?.map((item) => item.value) ?? null;
	assert.deepEqual(values(""), ["ask ", "ingest ", "lint "]);
	assert.deepEqual(values("i"), ["ingest "]);
	assert.deepEqual(values("ingest "), ["ingest personal ", "ingest work "]);
	assert.deepEqual(values("lint w"), ["lint work "]);
	assert.equal(values("ingest work "), null);
	assert.equal(values("ask \"wo"), null);
	assert.equal(values("work "), null);
	assert.equal(values("x"), null);
});

test("wikis", (t) => {
	const home = mkdtempSync(join(tmpdir(), "wiki-home-"));
	t.after(() => rmSync(home, { recursive: true }));
	mkdirSync(join(home, "wiki-b"));
	mkdirSync(join(home, "wiki-a"));
	mkdirSync(join(home, ".hidden"));
	writeFileSync(join(home, "notes.md"), "");
	let command;
	wikiExtension({
		registerCommand: (name, options) => { command = { name, ...options }; },
	});
	const previousHome = process.env.WIKI_HOME;
	t.after(() => {
		if (previousHome === undefined) delete process.env.WIKI_HOME;
		else process.env.WIKI_HOME = previousHome;
	});
	process.env.WIKI_HOME = home;
	const items = command.getArgumentCompletions("ingest ");
	assert.deepEqual(items.map((item) => item.value).sort(), ["ingest wiki-a ", "ingest wiki-b "]);
	process.env.WIKI_HOME = join(home, "missing");
	assert.equal(command.getArgumentCompletions("ingest "), null);
});

test("forwards", async () => {
	const run = async (commands, args) => {
		const sent = [];
		const notes = [];
		let command;
		wikiExtension({
			registerCommand: (name, options) => { command = { name, ...options }; },
			getCommands: () => commands,
			sendUserMessage: (...call) => sent.push(call),
		});
		await command.handler(args, { ui: { notify: (...call) => notes.push(call) } });
		return { name: command.name, sent, notes };
	};
	const installed = await run([{ name: "skill:wiki" }], "ingest work ~/a.md");
	assert.equal(installed.name, "wiki");
	assert.deepEqual(installed.sent, [["/skill:wiki ingest work ~/a.md", { expandPromptTemplates: true, deliverAs: "followUp" }]]);
	assert.deepEqual((await run([{ name: "skill:wiki" }], "")).sent[0][0], "/skill:wiki");
	const missing = await run([{ name: "wiki" }], "lint");
	assert.deepEqual(missing.sent, []);
	assert.equal(missing.notes.length, 1);
	assert.equal(missing.notes[0][1], "error");
});
