<!-- Trang 1 -->

# **HỆ THỐNG ĐẶT LỊCH KHÁM BỆNH TRỰC TUYẾN**

Đặng Thị Mai – 521H0007

<!-- Trang 2 -->

### **CHƯƠNG 1. GIỚI THIỆU**

Đề tài xây dựng hệ thống đặt lịch khám bệnh trực tuyến cho một chuỗi phòng
khám, phục vụ đồng thời hàng nghìn bệnh nhân vào giờ cao điểm.

### **CHƯƠNG 2. CƠ SỞ LÝ LUẬN**

Nhóm đã khảo sát các giải pháp hàng đợi tin nhắn và cơ sở dữ liệu phi quan
hệ trước khi lựa chọn công nghệ phù hợp (Nguyễn, 2021; Trần, 2022).

<!-- Trang 3 -->

### **CHƯƠNG 3. THIẾT KẾ HỆ THỐNG — XỬ LÝ NGƯỜI DÙNG ĐỒNG THỜI**

The system uses Apache Kafka to handle concurrent users khi nhiều bệnh nhân
cùng đặt lịch vào một khung giờ. The application uses MongoDB as the
primary database in the MERN stack architecture để lưu trữ hồ sơ bệnh nhân
một cách linh hoạt (Lê, 2020).

Hệ thống cũng sử dụng Docker để đóng gói từng microservice, cho phép dịch
vụ đặt lịch, dịch vụ thông báo và dịch vụ xác thực được triển khai độc lập
(Phạm & Võ, 2023).

<!-- Trang 4 -->

### **CHƯƠNG 4. TRIỂN KHAI**

Toàn bộ dịch vụ được đóng gói bằng Docker và triển khai trên một cụm
Kubernetes nhỏ dùng cho môi trường demo (Hoàng, 2019).

### **CHƯƠNG 5. KIỂM THỬ**

Nhóm mô phỏng 3.000 kết nối đồng thời để kiểm tra độ trễ của hệ thống thông
báo dựa trên Kafka.

### **CHƯƠNG 6. KẾT LUẬN**

Kiến trúc được chọn đáp ứng yêu cầu về xử lý đồng thời trong khi vẫn giữ
từng dịch vụ có thể triển khai độc lập.

### **TÀI LIỆU THAM KHẢO**

Nguyễn, T. (2021). Hàng đợi tin nhắn cho hệ thống quy mô lớn. Tạp chí Công nghệ phần mềm, 12(3), 45-58.

Trần, H. (2022). So sánh cơ sở dữ liệu quan hệ và phi quan hệ. ACM Computing Surveys, 54(2), 1-30.

Lê, K. (2020). MongoDB trong triển khai thực tế. IEEE Software, 37(4), 22-29.

Phạm, D., & Võ, T. (2023). Triển khai microservice với Docker và Kubernetes. Kỷ yếu ICSE, 200-210.

Hoàng, M. (2019). Mở rộng hệ thống thông báo với Apache Kafka. Tạp chí Hệ thống phân tán, 8(1), 5-19.
