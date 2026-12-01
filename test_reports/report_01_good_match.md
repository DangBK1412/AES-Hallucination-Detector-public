<!-- Trang 1 -->

# **STUDENT PORTAL WITH REAL-TIME NOTIFICATIONS**

## SOFTWARE ENGINEERING PROJECT

Nguyen Van An – 521H0001

<!-- Trang 2 -->

### **ABSTRACT**

This project builds a student portal that must remain responsive under a large
number of simultaneously connected users during exam result announcements.

<!-- Trang 3 -->

### **CHAPTER 1. INTRODUCTION**

The system is a web portal used by an entire university at once, so
concurrency and data consistency are first-class design concerns from day one.

### **CHAPTER 2. THEORETICAL BACKGROUND**

We reviewed message queues, relational and document databases, and
containerization platforms before choosing our stack (Nguyen, 2021; Tran, 2022).

<!-- Trang 4 -->

### **CHAPTER 3. SYSTEM DESIGN — HANDLING MANY CONCURRENT USERS**

The system uses Apache Kafka to handle concurrent users during peak traffic,
such as when exam results are published to the entire student body at once.
Kafka absorbs the burst of notification events and lets consumers process
them at a sustainable rate instead of overwhelming the database directly.

The application uses MongoDB as the primary database in the MERN stack
architecture, storing student profiles, notification history, and portal
content as flexible documents that map naturally onto the frontend's data
shape (Le, 2020).

The essay also mentions using Docker to containerize each microservice, so
that the notification service, the authentication service, and the portal
API can be deployed, scaled, and restarted independently of one another
(Pham & Vo, 2023).

<!-- Trang 5 -->

### **CHAPTER 4. IMPLEMENTATION**

The Kafka consumers, MongoDB replica set, and Dockerized services were all
deployed to a small Kubernetes cluster for the demo environment (Hoang, 2019).

### **CHAPTER 5. TESTING**

Load testing simulated 5,000 concurrent connections against the notification
endpoint to validate that the Kafka-backed design meets the target latency.

### **CHAPTER 6. CONCLUSION**

The chosen architecture satisfies the concurrency requirement while keeping
each service independently deployable.

<!-- Trang 6 -->

### **REFERENCES**

Nguyen, T. (2021). Message queues for web-scale systems. Journal of Software Engineering, 12(3), 45-58.

Tran, H. (2022). A comparison of relational and document databases. ACM Computing Surveys, 54(2), 1-30.

Le, K. (2020). MongoDB in production: lessons learned. IEEE Software, 37(4), 22-29.

Pham, D., & Vo, T. (2023). Microservice deployment with Docker and Kubernetes. Proceedings of ICSE, 200-210.

Hoang, M. (2019). Scaling notification systems with Apache Kafka. Journal of Distributed Systems, 8(1), 5-19.
