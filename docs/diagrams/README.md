# Diagrams

Mermaid sources (`.mmd`) with SVG and PNG exports. Regenerate after editing a source:

```sh
npx --yes @mermaid-js/mermaid-cli@11.4.2 -i docs/diagrams/erd.mmd -o docs/diagrams/erd.svg -b white
npx --yes @mermaid-js/mermaid-cli@11.4.2 -i docs/diagrams/erd.mmd -o docs/diagrams/erd.png -b white -s 2
```

The entity relationship diagram follows `backend/app/db/migrations.sql`; the relationships are logical, not foreign-key constraints.
