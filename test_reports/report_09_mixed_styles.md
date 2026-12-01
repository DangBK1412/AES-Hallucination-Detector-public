<!-- Trang 1 -->

# **MULTI-TENANT SAAS ANALYTICS DASHBOARD**

Bui Van Khoa – 521H0008

<!-- Trang 2 -->

### **CHAPTER 1. INTRODUCTION**

Đề tài xây dựng bảng điều khiển phân tích dữ liệu SaaS đa khách hàng
(multi-tenant), kết hợp tài liệu tham khảo kiểu APA lẫn kiểu IEEE trong
cùng một báo cáo để kiểm thử logic đếm trích dẫn hỗn hợp.

### **CHAPTER 2. THEORETICAL BACKGROUND**

Prior dashboard architectures were reviewed in both English and Vietnamese
sources (Nguyen, 2021) [1].

<!-- Trang 3 -->

### **CHAPTER 3. SYSTEM DESIGN**

Only Docker containerization is actually described in this report: the
essay mentions using Docker to containerize each microservice so that each
tenant's analytics job runs in isolation [2]. Apache Kafka and MongoDB are
NOT part of this design — the dashboard instead uses a single shared
PostgreSQL database with row-level security per tenant (Tran, 2022).

<!-- Trang 4 -->

### **CHAPTER 4. TENANT ISOLATION**

Each tenant's queries are scoped by a tenant_id column enforced at the
database layer, rather than through physical database separation (Le, 2020) [3].

### **CHAPTER 5. IMPLEMENTATION**

The dashboard backend and the per-tenant job runner are each shipped as
separate Docker images [4].

### **CHAPTER 6. TESTING**

Isolation was verified by attempting cross-tenant queries and confirming
they were rejected.

### **CHAPTER 7. CONCLUSION**

Mixing APA and IEEE citation styles in one document lets the pipeline's
citation counter pick whichever style yields more matches.

### **REFERENCES**

Nguyen, T. (2021). Dashboard architectures for SaaS products. Journal of Software Engineering, 12(3), 45-58.

Tran, H. (2022). Row-level security in multi-tenant databases. ACM Computing Surveys, 54(2), 1-30.

Le, K. (2020). Tenant isolation strategies. IEEE Software, 37(4), 22-29.

[1] J. Kreps, "Kafka: a distributed messaging system for log processing," Proc. NetDB, 2011.

[2] D. Merkel, "Docker: lightweight Linux containers," Linux Journal, 2014.

[3] PostgreSQL Global Development Group, "Row security policies," PostgreSQL Documentation, 2021.

[4] Docker Inc., "Best practices for writing Dockerfiles," Docker Documentation, 2022.
