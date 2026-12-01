<!-- Trang 1 -->

# **WAREHOUSE INVENTORY TRACKER**

Pham Quoc Cuong – 521H0003

<!-- Trang 2 -->

### **CHAPTER 1. INTRODUCTION**

An inventory tracker for a mid-size warehouse chain, covering barcode
scanning, stock alerts, and multi-branch synchronization.

### **CHAPTER 2. THEORETICAL BACKGROUND**

We surveyed existing inventory systems before designing our own (Nguyen, 2021).

<!-- Trang 3 -->

### **CHAPTER 3. SYSTEM DESIGN — HANDLING CONCURRENT USERS**

The system uses Apache Kafka to handle concurrent users when multiple
warehouse branches update stock counts at the same time. The application
uses MongoDB as the primary database in the MERN stack architecture. The
essay also mentions using Docker to containerize each microservice.

Only one other source is cited in this entire report (Tran, 2022), which is
intentional: this sample is meant to fail the "minimum 5 citations" rubric
check while still having six full chapters.

<!-- Trang 4 -->

### **CHAPTER 4. IMPLEMENTATION**

Barcode scanning was implemented with a standard USB scanner driver.

### **CHAPTER 5. TESTING**

Stock synchronization was tested across three simulated branch nodes.

### **CHAPTER 6. CONCLUSION**

The system meets the functional requirements for a single-tenant deployment.

### **REFERENCES**

Nguyen, T. (2021). Message queues for web-scale systems. Journal of Software Engineering, 12(3), 45-58.

Tran, H. (2022). A comparison of relational and document databases. ACM Computing Surveys, 54(2), 1-30.
