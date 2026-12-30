import { msg } from "./i18n";
import { type Cell, type Column, imageOf } from "./graph";

/** What a user can paste to ask an endpoint for its first answer. */
export const LANGUAGES = ["Python", "curl", "PowerShell"] as const;
export type Language = (typeof LANGUAGES)[number];

export function exampleOf(language: Language, address: string, columns: Column[], sample: Cell[]): string {
  if (imageOf(columns)) return imageExample(language, address);
  const row = Object.fromEntries(columns.map((c, i) => [c.name, sample[i] ?? null]));
  const body = JSON.stringify({ rows: [row] });
  if (language === "Python") {
    // JSON is Python too, but for a missing value.
    const fields = Object.entries(row).map(([k, v]) => `    ${JSON.stringify(k)}: ${v === null ? msg.requests.none : JSON.stringify(v)},`);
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

function imageExample(language: Language, address: string): string {
  if (language === "Python") {
    return `import requests

with open("photo.jpg", "rb") as photo:
    answer = requests.post(
        "${address}",
        headers={"Authorization": "Bearer YOUR_KEY", "Content-Type": "image/jpeg"},
        data=photo,
    )
print(answer.json())`;
  }
  if (language === "curl") {
    return `curl "${address}" \\
  -H "Authorization: Bearer YOUR_KEY" \\
  -H "Content-Type: image/jpeg" \\
  --data-binary "@photo.jpg"`;
  }
  return `Invoke-RestMethod "${address}" -Method Post \`
  -Headers @{ Authorization = "Bearer YOUR_KEY" } \`
  -ContentType "image/jpeg" \`
  -InFile "photo.jpg" | ConvertTo-Json -Depth 5`;
}
