<!-- Trang 1 -->

# **REAL-TIME COLLABORATIVE WHITEBOARD**

Vo Minh Duc – 521H0004

<!-- Trang 2 -->

### **CHAPTER 1. INTRODUCTION**

A collaborative whiteboard where many users draw on the same canvas at once.
All citations in this report use IEEE numeric style instead of APA, to test
the alternate citation-counting path.

### **CHAPTER 2. THEORETICAL BACKGROUND**

Prior work on operational transforms and CRDTs informs our conflict
resolution strategy [1][2].

<!-- Trang 3 -->

### **CHAPTER 3. SYSTEM DESIGN — HANDLING CONCURRENT USERS**

The system uses Apache Kafka to handle concurrent users, broadcasting
draw events to every connected client [3]. The application uses MongoDB
as the primary database in the MERN stack architecture, persisting board
snapshots for late-joining users [4]. The essay also mentions using Docker
to containerize each microservice, so the whiteboard, chat, and presence
services can scale independently [5].

<!-- Trang 4 -->

### **CHAPTER 4. IMPLEMENTATION**

Each drawing stroke is serialized as a small JSON event and streamed
through Kafka to all subscribers [6].

### **CHAPTER 5. TESTING**

Twenty simulated clients drew simultaneously on the same board to verify
convergence of the final canvas state.

### **CHAPTER 6. CONCLUSION**

IEEE-style numeric citations were used consistently throughout this report.

### **REFERENCES**

[1] C. Sun and C. Ellis, "Operational transformation in real-time group editors," Proc. CSCW, 1998.

[2] M. Kleppmann and A. Beresford, "A conflict-free replicated JSON datatype," IEEE Trans. Parallel Distrib. Syst., 2017.

[3] J. Kreps, "Kafka: a distributed messaging system for log processing," Proc. NetDB, 2011.

[4] MongoDB Inc., "MongoDB replication and sharding guide," MongoDB Documentation, 2020.

[5] D. Merkel, "Docker: lightweight Linux containers," Linux Journal, 2014.

[6] R. Fielding, "Architectural styles for network-based software," PhD dissertation, UC Irvine, 2000.
