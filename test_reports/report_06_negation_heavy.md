<!-- Trang 1 -->

# **STATIC SITE GENERATOR FOR A SMALL BLOG**

Nguyen Thi Hoa – 521H0006

<!-- Trang 2 -->

### **CHAPTER 1. INTRODUCTION**

A static site generator for a personal blog, written to explicitly document
what the system does NOT do, for readers evaluating whether it fits their
needs.

### **CHAPTER 2. THEORETICAL BACKGROUND**

We reviewed several static site generators before deciding not to reuse any
of them directly (Nguyen, 2021; Tran, 2022; Le, 2020).

<!-- Trang 3 -->

### **CHAPTER 3. SYSTEM DESIGN**

The system does not use Apache Kafka, because there is no concurrent write
traffic to coordinate — pages are generated once at build time. The
application does not use MongoDB as a primary database; it has no database
at all, since content lives in plain Markdown files. The essay also
clarifies that Docker is not used to containerize each microservice,
because there is no microservice architecture here — the generator is a
single command-line tool (Pham, 2023; Hoang, 2019).

<!-- Trang 4 -->

### **CHAPTER 4. IMPLEMENTATION**

The generator reads Markdown files, applies a template, and writes static
HTML — no server-side runtime is involved at all.

### **CHAPTER 5. TESTING**

Build output was diffed against a known-good snapshot to catch regressions.

### **CHAPTER 6. CONCLUSION**

By stating clearly what the system does not include, this report is
designed to test the negation-detection path of the claim-flagging logic.

### **REFERENCES**

Nguyen, T. (2021). A survey of static site generators. Web Engineering Review, 5(2), 12-20.

Tran, H. (2022). Build-time rendering vs runtime rendering. IEEE Software, 39(3), 51-59.

Le, K. (2020). Markdown-driven content pipelines. ACM Queue, 18(4), 22-31.

Pham, D. (2023). When not to use containers. Proceedings of DevOps Summit, 40-48.

Hoang, M. (2019). Simplicity in small software tools. Journal of Software Practice, 27(1), 5-14.
