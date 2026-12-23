import type { GroupState } from "../types";
import { formatPaise, formatSignedPaise } from "./money";

/**
 * Build a copy-ready WhatsApp summary from backend-provided balances and
 * settlements. It only formats values for display; it never adjusts amounts.
 */
export function buildWhatsAppSummary(
  group: GroupState,
  inviteUrl?: string | null,
): string {
  const lines: string[] = [];
  lines.push(`*${group.name}* — Voice Splitter summary`);
  lines.push("");

  lines.push("*Balances*");
  if (group.balances.length === 0) {
    lines.push("• No members yet");
  } else {
    for (const row of group.balances) {
      lines.push(`• ${row.name}: ${formatSignedPaise(row.balance_paise)}`);
    }
  }

  lines.push("");
  lines.push("*Settle up*");
  if (group.settlements.length === 0) {
    lines.push("All settled up — no payments needed.");
  } else {
    for (const settlement of group.settlements) {
      lines.push(
        `• ${settlement.from_name} → ${settlement.to_name}: ${formatPaise(settlement.amount_paise)}`,
      );
      if (settlement.upi_link) {
        lines.push(`  ${settlement.upi_link}`);
      }
    }
  }

  lines.push("");
  if (inviteUrl) {
    lines.push(`Join the group: ${inviteUrl}`);
    lines.push("");
  }
  lines.push("_Splits calculated in integer paise by Voice Splitter._");
  return lines.join("\n");
}
