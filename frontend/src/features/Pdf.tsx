import { Document, Page, pdfjs } from "react-pdf";
import { useState } from "react";
pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();
export default function Pdf({ file }: { file: File }) {
  const [page, set] = useState(1),
    [count, total] = useState(0);
  return (
    <div className="max-h-96 overflow-auto">
      <div className="row">
        <button disabled={page === 1} onClick={() => set(page - 1)}>
          Previous
        </button>
        {page} / {count}
        <button disabled={page >= count} onClick={() => set(page + 1)}>
          Next
        </button>
      </div>
      <Document file={file} onLoadSuccess={(pdf) => total(pdf.numPages)}>
        <Page
          pageNumber={page}
          width={Math.min(window.innerWidth - 85, 600)}
          renderAnnotationLayer={false}
          renderTextLayer={false}
        />
      </Document>
    </div>
  );
}
