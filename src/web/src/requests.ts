import type { Cell, Column } from "./graph";

/** What a user can paste to ask an endpoint for its first answer. */
export const LANGUAGES = ["Python", "curl", "PowerShell"] as const;
export type Language = (typeof LANGUAGES)[number];

export function exampleOf(language: Language, address: string, columns: Column[], sample: Cell[]): string {
  const row = Object.fromEntries(columns.map((c, i) => [c.name, sample[i] ?? null]));
  const body = JSON.stringify({ rows: [row] });
  if (language === "Python") {
    // JSON is Python too, but for a missing value.
    const fields = Object.entries(row).map(([k, v]) => `    ${JSON.stringify(k)}: ${v === null ? "None" : JSON.stringify(v)},`);
    return `import requests

row = {
${fields.join("\n")}
}
answer = requests.post(
    "${address}",
    headers={"Authorization": "Bearer YOUR_KEY"},
    json={"rows": [row]},
)
print(answer.json())`;
  }
  if (language === "curl") {
    return `curl "${address}" \\
  -H "Authorization: Bearer YOUR_KEY" \\
  -H "Content-Type: application/json" \\
  -d '${body.replaceAll("'", `'\\''`)}'`;
  }
  // As bytes, because Windows PowerShell sends text without its accents and Arabic letters.
  return `$body = '${body.replaceAll("'", "''")}'
Invoke-RestMethod "${address}" -Method Post \`
  -Headers @{ Authorization = "Bearer YOUR_KEY" } \`
  -ContentType "application/json" \`
  -Body ([Text.Encoding]::UTF8.GetBytes($body)) | ConvertTo-Json -Depth 5`;
}
