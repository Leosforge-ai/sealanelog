import type { ReactNode } from 'react'

/** A plain table: the accessible view of every chart, and the heat map's list of cells. */
export type Column<T> = { key: string; label: string; value: (row: T) => ReactNode; numeric?: boolean }

export function DataTable<T>({ rows, columns, caption }: { rows: T[]; columns: Column<T>[]; caption: string }) {
  return (
    <div className="scroll-x" role="region" aria-label={caption} tabIndex={0}>
      <table className="an-table">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>{columns.map((column) => <th key={column.key} scope="col" className={column.numeric ? 'num' : ''}>{column.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>{columns.map((column) => (
              <td key={column.key} className={column.numeric ? 'num' : ''}>{column.value(row)}</td>
            ))}</tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
