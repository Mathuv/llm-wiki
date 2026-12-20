import { readdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import type { AutocompleteItem } from "@earendil-works/pi-tui";

const OPERATIONS = ["ask", "ingest", "lint"];

export function listWikis(home = process.env.WIKI_HOME ?? join(homedir(), "kb")): string[] {
	try {
		return readdirSync(home, { withFileTypes: true })
			.filter((entry) => entry.isDirectory() && !entry.name.startsWith("."))
			.map((entry) => entry.name);
	} catch {
		return [];
	}
}

export function completeArguments(prefix: string, wikis: string[]): AutocompleteItem[] | null {
	const words = prefix.trimStart().split(/\s+/);
	const last = words[words.length - 1];
	const head = words.slice(0, -1);
	let names: string[];
	if (head.length === 0) names = OPERATIONS;
	else if (head.length === 1 && OPERATIONS.includes(head[0])) names = wikis;
	else return null;
	const items = names
		.filter((name) => name.startsWith(last))
		.map((name) => ({ value: `${[...head, name].join(" ")} `, label: name }));
	return items.length > 0 ? items : null;
}

export default function (pi: ExtensionAPI) {
	pi.registerCommand("wiki", {
		description: "Run the wiki skill: ask|ingest|lint [<wiki>] [<question or source>]",
		getArgumentCompletions: (prefix) => completeArguments(prefix, listWikis()),
		handler: async (args, ctx) => {
			if (!pi.getCommands().some((command) => command.name === "skill:wiki")) {
				ctx.ui.notify("The wiki skill is not installed. See the README of Mathuv/llm-wiki.", "error");
				return;
			}
			pi.sendUserMessage(`/skill:wiki ${args}`.trim(), { expandPromptTemplates: true, deliverAs: "followUp" });
		},
	});
}
