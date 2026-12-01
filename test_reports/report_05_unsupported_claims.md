<!-- Trang 1 -->

# **PERSONAL BUDGET TRACKER**

Tran Ngoc Anh – 521H0005

<!-- Trang 2 -->

### **CHAPTER 1. INTRODUCTION**

A single-user budget tracker with no concurrency requirements at all — it
runs entirely on one person's phone.

### **CHAPTER 2. THEORETICAL BACKGROUND**

We compared local-first storage approaches against cloud-synced ones
(Nguyen, 2021; Tran, 2022; Le, 2020).

<!-- Trang 3 -->

### **CHAPTER 3. SYSTEM DESIGN**

The entire application is a single offline-first mobile app backed by an
embedded SQLite database. There is no server component, no message broker,
and no container orchestration of any kind — every feature runs inside one
process on the user's device (Pham, 2023).

Data is synced to the user's personal cloud drive as a plain encrypted file
once a day. Categories, budgets, and transactions are all stored in a
handful of local tables (Hoang, 2019).

<!-- Trang 4 -->

### **CHAPTER 4. IMPLEMENTATION**

The mobile client was built as a single Flutter app with no backend service
to deploy or scale.

### **CHAPTER 5. TESTING**

Testing focused on offline reliability and correct handling of the daily
sync file.

### **CHAPTER 6. CONCLUSION**

This report intentionally contains none of the technologies (Kafka, MongoDB,
Docker) that the AES feedback stage checks for by default — every generated
claim about them should come back as an evidence-retrieval mismatch or an
unsupported hallucination.

### **REFERENCES**

Nguyen, T. (2021). Local-first software design. Communications of the ACM, 63(9), 44-52.

Tran, H. (2022). Offline-first mobile architectures. IEEE Software, 39(1), 60-68.

Le, K. (2020). SQLite as an embedded database. ACM Queue, 18(2), 33-40.

Pham, D. (2023). Encrypted personal cloud sync. Journal of Mobile Computing, 11(4), 88-97.

Hoang, M. (2019). Designing single-user offline apps. Proceedings of MobileSoft, 120-129.
