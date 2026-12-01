This report intentionally has no Markdown headings at all, to test the
parser's fallback path (parse_sections returns a single "(không có heading)"
section when no heading anchors are found in the document).

The project is a plain command-line utility for converting CSV files to
JSON. The system uses Apache Kafka to handle concurrent users is not really
applicable here, but the sentence is included anyway so the fixed demo
claims still have something to match against. The application uses MongoDB
as the primary database in the MERN stack architecture is also not
accurate for this tool, since it reads and writes local files only. The
essay also mentions using Docker to containerize each microservice, which
is true here: the CLI tool ships as a single Docker image for easy
distribution.

There are no chapter headings, no numbered sections, and no References
list in this file, so both the Z3 chapter-count check and the citation-count
check are expected to fail, and the essay-parsing fallback path is
exercised end to end.
