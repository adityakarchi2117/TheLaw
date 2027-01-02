import { useState } from "react";
import {
  useReactTable,
  getCoreRowModel,
  getSortedRowModel,
  getFilteredRowModel,
  getPaginationRowModel,
  flexRender,
  type ColumnDef,
} from "@tanstack/react-table";
import { useSearch } from "../../hooks/useSearch";
export default function Grid<T>({
  data,
  columns,
}: {
  data: T[];
  columns: ColumnDef<T>[];
}) {
  const [q, set] = useState(""),
    globalFilter = useSearch(q);
  const t = useReactTable({
    data,
    columns,
    state: { globalFilter },
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getFilteredRowModel: getFilteredRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
  });
  return (
    <>
      <input
        aria-label="Search records"
        placeholder="Search records…"
        value={q}
        onChange={(e) => set(e.target.value)}
      />
      <div className="overflow-auto">
        <table>
          <thead>
            {t.getHeaderGroups().map((g) => (
              <tr key={g.id}>
                {g.headers.map((h) => (
                  <th key={h.id}>
                    <button
                      disabled={!h.column.getCanSort()}
                      onClick={h.column.getToggleSortingHandler()}
                    >
                      {flexRender(h.column.columnDef.header, h.getContext())}
                      {h.column.getIsSorted() === "asc"
                        ? " ↑"
                        : h.column.getIsSorted()
                          ? " ↓"
                          : h.column.getCanSort()
                            ? " ↕"
                            : ""}
                    </button>
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {t.getRowModel().rows.map((r) => (
              <tr key={r.id}>
                {r.getVisibleCells().map((c) => (
                  <td key={c.id}>
                    {flexRender(c.column.columnDef.cell, c.getContext())}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!t.getRowModel().rows.length ? (
        <p>No matching records.</p>
      ) : (
        <div className="between">
          <button
            disabled={!t.getCanPreviousPage()}
            onClick={() => t.previousPage()}
          >
            Previous
          </button>
          {t.getState().pagination.pageIndex + 1} / {t.getPageCount()}
          <button disabled={!t.getCanNextPage()} onClick={() => t.nextPage()}>
            Next
          </button>
        </div>
      )}
    </>
  );
}
