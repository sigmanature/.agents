const REMINDER = `## CRITICAL: AGENTS.md Compliance

The following AGENTS.md files are loaded in your system prompt. You MUST read them immediately with the Read tool and follow every rule in them throughout this session:

- Global: ~/.config/opencode/AGENTS.md
- Project (when in learn_os): AGENTS.md (in the current project root)
READ these files NOW. Do NOT skip. Every rule in them applies to every task in this session.`

export const AgreementReminderPlugin = async ({ client }: { client: any }) => {
  return {
    event: async ({ event }: { event: { type: string; properties: any } }) => {
      if (event.type !== 'session.created') return

      const sessionId = event.properties?.sessionID || event.properties?.id
      if (!sessionId) return

      try {
        await client.session.prompt({
          path: { id: sessionId },
          body: {
            noReply: true,
            parts: [{ type: 'text', text: REMINDER }],
          },
        })
      } catch {
        // session might not be ready yet — compacting hook serves as fallback
      }
    },

    'experimental.session.compacting': async (input: any, output: any) => {
      output.context.push(`## AGENTS.md Rule Persistence

The following AGENTS.md rules MUST persist across compaction and continue to be followed:

${REMINDER}`)
    },
  }
}
