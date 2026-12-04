# Kịch Bản Báo Cáo Tiến Độ Tuần (Weekly Report - 22 Slides)

* **Tên đề tài (Tiếng Anh):** *Hierarchical Layout Encoding and Segment Context Modeling for Key Information Extraction*
* **Tên đề tài (Tiếng Việt):** *Mã hóa bố cục phân cấp và Mô hình hóa ngữ cảnh phân đoạn cho Bài toán trích xuất thông tin chính*
* **Người trình bày:** Phạm Nhật Minh (MSSV: 21020651 - Lớp: QH-2021-I/CQ - Ngành: Hệ thống thông tin)
* **Giảng viên hướng dẫn:** TS. Phạm Thị Quỳnh Trang (Khoa Công nghệ thông tin, Trường Đại học Công nghệ - ĐHQGHN)
* **Slide trình chiếu:** [`weekly_update_slides.pdf`](file:///c:/Users/nhatm/.gemini/antigravity/scratch/layoutlmv3-1/thesis/presentation/weekly_update_slides.pdf) | [`weekly_update_slides.pptx`](file:///c:/Users/nhatm/.gemini/antigravity/scratch/layoutlmv3-1/thesis/presentation/weekly_update_slides.pptx)
* **Phong cách:** Ngắn gọn, trực quan, tập trung nêu bật những nội dung đã hoàn thiện trong khóa luận, ý nghĩa khoa học của từng kết quả thực nghiệm (kết quả đó chứng minh điều gì) và tổng hợp số trang chi tiết của bản thảo khóa luận (khi tính và không tính hình vẽ, bảng biểu, sơ đồ, đồ thị).

---

## Slide 1 - Trang Bìa (Title Slide)

> **[Chỉ dẫn trình chiếu: Mở Slide 1 - Hiển thị tên đề tài chính thức, Người trình bày Phạm Nhật Minh và Giảng viên hướng dẫn TS. Phạm Thị Quỳnh Trang.]**
>
> *"Dạ em chào cô Trang ạ. Hôm nay em xin phép báo cáo với cô bản tổng hợp tiến độ mới nhất của khóa luận tốt nghiệp với đề tài: **'Mã hóa bố cục phân cấp và Mô hình hóa ngữ cảnh phân đoạn cho Bài toán trích xuất thông tin chính'** (*Hierarchical Layout Encoding and Segment Context Modeling for Key Information Extraction*).*
>
> *Bài báo cáo hôm nay gồm hai phần chính: Phần đầu (Slide 2 đến Slide 14) điểm lại nhanh kiến trúc 4 thành phần đề xuất cùng minh họa thực tế trên tài liệu; Phần hai (Slide 15 đến Slide 21) tóm tắt ngắn gọn các nội dung thực nghiệm và bố cục mới nhất đã hoàn thiện trong quyển khóa luận, tập trung làm rõ ý nghĩa đóng góp của từng kết quả cũng như thống kê chi tiết dung lượng trang của khóa luận ạ."*

---

## Slide 2 - Sơ Đồ Kiến Trúc Tổng Thể (Model Architecture)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 2 - Khung hình hiển thị sơ đồ kiến trúc tổng thể với dải tiêu đề dọc "Model Architecture" bên trái.]**
>
> *"Dạ, ở Slide 2 là sơ đồ kiến trúc tổng thể của mô hình LayoutLMv3 tăng cường nhận thức cấu trúc.*
>
> *Để giải quyết 3 hạn chế của khâu tinh chỉnh ở cấp độ token - gồm khó xác định tọa độ cột văn bản từ vị trí phẳng $(x_0, y_0, x_1, y_1)$, nhiễu nhãn nội đoạn kèm đứt gãy cặp khóa - giá trị, và tràn ranh giới giữa các thực thể liền kề trên cùng một dòng - mô hình tích hợp 4 thành phần bổ trợ:*
> 1. ***Hierarchical Position Encoding (HPE)** bổ sung thông tin dòng, cột và khối ở đầu vào.*
> 2. ***Segment Context Module (SCM)** mô hình hóa ngữ cảnh phân đoạn liên dòng kèm chỉ báo điểm đầu đoạn ở đầu ra mạng khung.*
> 3. *Hai hàm mất mát phụ trợ khi huấn luyện là **Intra-Line Boundary Loss ($\mathcal{L}_{\text{bound}}$)** và **Cross-Modal Contrastive Loss ($\mathcal{L}_{\text{cont}}$)** - cả hai nhánh này đều được gỡ bỏ hoàn toàn khi suy luận."*

---

## Slide 3 - Hierarchical Position Encoding (HPE) - Ví Dụ 1: FUNSD (Biểu Mẫu Nhiều Cột)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 3 - Khối HPE bên trái và ví dụ biểu mẫu FUNSD nhiều cột bên phải.]**
>
> *"Ở Slide 3 là thành phần thứ nhất: **Mã hóa vị trí phân cấp (HPE)**. HPE gán cho mỗi token 3 chỉ số cấu trúc rời rạc gồm dòng ($id_l$), cột ($id_c$) và khối ($id_b$) trước tầng tự chú ý. Trên biểu mẫu FUNSD nhiều cột, chỉ số cột ($id_c$) giúp phân tách rạch ròi các trường có cùng tung độ $y$ nhưng nằm ở hai cột khác nhau, tránh ghép chéo khóa và giá trị giữa hai cột."*

---

## Slide 4 - Hierarchical Position Encoding (HPE) - Ví Dụ 2: CORD (Hóa Đơn Nhiều Dòng)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 4 - Khối HPE bên trái và ví dụ biên lai CORD nhiều dòng bên phải.]**
>
> *"Slide 4 minh họa HPE trên biên lai bán lẻ CORD có nhiều dòng món ăn xếp sát nhau. Chỉ số dòng ($id_l$) giữ vững thứ tự đọc theo hàng ngang ngay cả khi ảnh biên lai bị nghiêng, khóa chặt từng đơn giá với đúng mặt hàng trên cùng dòng."*

---

## Slide 5 - LayoutLMv3 Multimodal Backbone - Ví Dụ 1: FUNSD (Tiêu Đề & Con Dấu)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 5 - Khối Multimodal Backbone bên trái và ví dụ tiêu đề FUNSD bên phải.]**
>
> *"Slide 5 minh họa vai trò của **Mạng khung đa phương thức LayoutLMv3**, nơi token văn bản, tọa độ 2D và 196 mảnh hình ảnh ($16 \times 16$) được kết hợp đồng thời. Trên biểu mẫu FUNSD bị mờ nét OCR hoặc có dấu mộc đè lên chữ, đặc trưng hình ảnh giúp khôi phục chính xác ngữ nghĩa tiêu đề `HEADER`."*

---

## Slide 6 - LayoutLMv3 Multimodal Backbone - Ví Dụ 2: CORD (Tổng Tiền In Đậm)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 6 - Khối Backbone bên trái và ví dụ tổng tiền CORD bên phải.]**
>
> *"Ở Slide 6, trên biên lai CORD, các mảnh hình ảnh nắm bắt kích thước phông chữ và độ in đậm, giúp mô hình phân biệt con số tổng tiền thanh toán in lớn ở cuối hóa đơn với các đơn giá món ăn thông thường."*

---

## Slide 7 - Segment Context Module (SCM) - Ví Dụ 1: FUNSD (Chống Nhiễu Nhãn Nội Đoạn)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 7 - Khối SCM bên trái và ví dụ câu hỏi dài trên FUNSD bên phải.]**
>
> *"Slide 7 trình bày **Mô-đun phân đoạn ngữ cảnh (SCM)**. SCM gộp trung bình token theo dòng, mô hình hóa ngữ cảnh liên dòng qua tầng Transformer gắn cổng ReZero, rồi truyền đồng thuận phân đoạn kèm chỉ báo đầu đoạn về từng token. Nhờ đó, các cụm câu hỏi hoặc câu trả lời dài trên FUNSD không còn bị nhiễu nhãn giữa chừng."*

---

## Slide 8 - Segment Context Module (SCM) - Ví Dụ 2: CORD (Liên Kết Cặp Khóa - Giá Trị)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 8 - Khối SCM bên trái và ví dụ các con số thanh toán trên CORD bên phải.]**
>
> *"Ở Slide 8, trên biên lai CORD, cơ chế tự chú ý hai chiều giữa các phân đoạn trong SCM giúp truyền ngữ nghĩa từ các nhãn khóa bên trái (`TOTAL`, `CASH`, `CHANGE`) sang các con số đứng độc lập bên phải để phân loại chính xác."*

---

## Slide 9 - Intra-Line Boundary Loss ($\mathcal{L}_{\text{bound}}$) - Ví Dụ 1: FUNSD (Tách Khóa - Giá Trị Cùng Dòng)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 9 - Khối Boundary Loss bên trái và ví dụ dòng `TO: George Baroody` bên phải.]**
>
> *"Slide 9 là **Hàm mất mát ranh giới nội dòng ($\mathcal{L}_{\text{bound}}$)**. Trong lúc huấn luyện, mô hình giám sát trực tiếp các cặp token liên tiếp cùng dòng để phát hiện điểm đổi thực thể. Trên biểu mẫu FUNSD như dòng `TO: George Baroody`, $\mathcal{L}_{\text{bound}}$ ngăn hiện tượng gộp chung câu hỏi và câu trả lời nằm liền kề."*

---

## Slide 10 - Intra-Line Boundary Loss ($\mathcal{L}_{\text{bound}}$) - Ví Dụ 2: CORD (Tách Số Lượng, Tên Món, Đơn Giá)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 10 - Khối Boundary Loss bên trái và dòng món ăn CORD bên phải.]**
>
> *"Slide 10 minh họa $\mathcal{L}_{\text{bound}}$ trên các dòng hóa đơn CORD dày đặc, giúp tách sắc nét ba thực thể liên tiếp gồm số lượng, tên món và thành tiền trên cùng một hàng ngang."*

---

## Slide 11 - Cross-Modal Contrastive Loss ($\mathcal{L}_{\text{cont}}$) - Ví Dụ 1: CORD (Chống Nhiễu Hình Mờ Nền)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 11 - Khối Contrastive Loss bên trái và biên lai CORD có watermark bên phải.]**
>
> *"Slide 11 trình bày **Hàm mất mát tương phản đa phương thức ($\mathcal{L}_{\text{cont}}$)**. Mô-đun này căn chỉnh biểu diễn token trước SCM với các mảnh hình ảnh đã ngắt gradient thông qua bộ chiếu MLP 2 tầng, độ phủ diện tích liên tục 2D IoA ($\tau = 0.10$), lịch trình khởi động tuyến tính và điều chuẩn tương phản có giám sát theo loại thực thể (SupCon). Trên biên lai CORD, $\mathcal{L}_{\text{cont}}$ vừa chống nhiễu hình mờ nền vừa tách biệt các lớp dễ nhầm như món phụ và món chính."*

---

## Slide 12 - Cross-Modal Contrastive Loss ($\mathcal{L}_{\text{cont}}$) - Ví Dụ 2: FUNSD (Chống Nhiễu Lề Quét & Lỗ Bấm)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 12 - Khối Contrastive Loss bên trái và biểu mẫu FUNSD có lỗ bấm lề bên phải.]**
>
> *"Slide 12 minh họa $\mathcal{L}_{\text{cont}}$ trên biểu mẫu quét FUNSD: nhờ chỉ gán trọng số dương theo tỷ lệ diện tích giao cắt thực tế giữa từ và mảnh ảnh, các vết đục lỗ hoặc vệt đen mép quét bị đẩy ra xa khỏi biểu diễn văn bản."*

---

## Slide 13 & Slide 14 - Multi-Task Training Objective (FUNSD & CORD)

> **[Chỉ dẫn trình chiếu: Lướt qua Slide 13 và Slide 14 - Hàm mục tiêu đa nhiệm và kết quả dự đoán trên FUNSD, CORD.]**
>
> *"Slide 13 và Slide 14 tổng hợp **Hàm mục tiêu huấn luyện đa nhiệm** kết hợp đồng thời mất mát phân loại token, mất mát ranh giới nội dòng và mất mát tương phản đa phương thức. Khi suy luận, toàn bộ các nhánh mất mát phụ trợ được gỡ bỏ, giữ cho mô hình gọn nhẹ nhưng trích xuất chính xác trên cả biểu mẫu hành chính lẫn biên lai bán lẻ."*

---

## Slide 15 - Kết Quả Thực Nghiệm Chính & Xây Dựng Hàm Tương Phản (Mục 4.3)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 15 - Đồ thị cột dọc so sánh F1 trung bình 3 seed (bên trái) và tóm tắt nội dung bổ sung + ý nghĩa khoa học (bên phải).]**
>
> *"Dạ, bắt đầu từ Slide 15 là phần tổng hợp ngắn gọn các nội dung thực nghiệm trong Chương 4 và ý nghĩa đóng góp của từng phần đối với khóa luận.*
>
> *Ở **Mục 4.3**, trên hệ thống 2x GPU NVIDIA A100 (80 GB VRAM mỗi GPU) qua 3 seed ngẫu nhiên, em trình bày đồ thị cột dọc đối sánh hiệu năng tổng thể (Hình 4.1) cùng bảng phân tích quá trình hoàn thiện công thức hàm tương phản $\mathcal{L}_{\text{cont}}$ (Bảng 4.3).*
> * *Ý nghĩa thứ nhất: Kết quả chứng minh mô hình đầy đủ 4 thành phần vượt qua LayoutLMv3 gốc một cách nhất quán trên cả hai tập dữ liệu và hai quy mô mạng (đạt **91.72%** và **93.05%** trên FUNSD; **97.01%** và **97.29%** trên CORD).*
> * *Ý nghĩa thứ hai: Bảng phân tích thành phần $\mathcal{L}_{\text{cont}}$ chứng minh rằng nếu chỉ căn chỉnh hình học đơn thuần giữa từ và mảnh ảnh thì chưa đủ để phân biệt các trường biên lai có phông chữ giống nhau; việc kết hợp thêm điều chuẩn tương phản theo loại thực thể (SupCon) chính là chìa khóa nâng tỷ lệ khớp tuyệt đối toàn hóa đơn lên **82.00%**.*
> * *Ý nghĩa thứ ba: Chứng minh nhận thức cấu trúc hiệu quả hơn việc chỉ tăng kích thước mạng - mô hình `base` 12 tầng của khóa luận (**91.72%**) vượt qua cả mô hình `large` 24 tầng gốc (**91.56%**), đồng thời giảm **6.4 lần** phương sai giữa các seed trên tập CORD `large`."*

---

## Slide 16 - Nghiên Cứu Cắt Giảm & Phân Tích Theo Lớp / Ranh Giới (Mục 4.4 & 4.6)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 16 - Biểu đồ cắt giảm trên FUNSD-large ở trên và đồ thị cột dọc phân tích theo lớp ở dưới (bên trái) + ý nghĩa đóng góp (bên phải).]**
>
> *"Ở Slide 16 (tương ứng **Mục 4.4 và Mục 4.6**), khóa luận đã tách nghiên cứu cắt giảm thành 2 bảng rõ ràng cho quy mô `base` (Bảng 4.5) và `large` (Bảng 4.6), kết hợp cùng thống kê phân loại lỗi ranh giới và biểu đồ cột dọc theo từng lớp thực thể (Hình 4.6):*
> * *Thứ nhất, kết quả cắt giảm chứng minh **không có mô-đun nào bị dư thừa** - việc lược bỏ bất kỳ thành phần nào trong 4 thành phần đều làm giảm điểm F1 trên bố cục phức tạp.*
> * *Thứ hai, khẳng định **SCM là mô-đun đóng góp lớn nhất** (giảm tới **-2.04%** khi bị loại bỏ trên FUNSD `large`), chứng minh ngữ cảnh liên dòng là yếu tố cốt lõi để gắn kết cặp khóa - giá trị.*
> * *Thứ ba, chứng minh các mô-đun giải quyết đúng mục tiêu thiết kế ban đầu: lỗi tách/gộp ranh giới giảm **82.6%** trên FUNSD và hơn **61%** trên CORD, trong khi các lớp thưa và khó nhất như tiêu đề `Header` tăng mạnh **+5.61%** và món phụ `MENU_SUB` tăng **+1.82%**."*

---

## Slide 17 - Phân Tích Ma Trận Nhầm Lẫn - Confusion Matrix (Mục 4.5.1)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 17 - Hai biểu đồ nhiệt Ma trận nhầm lẫn trên FUNSD và CORD (bên trái) + ý nghĩa đóng góp (bên phải).]**
>
> *"Slide 17 tóm tắt đóng góp của **Mục 4.5.1 - Phân tích Ma trận nhầm lẫn (Confusion Matrix)** trên cả FUNSD và CORD:*
> * *Nếu chỉ nhìn vào điểm F1 tổng hợp, ta không biết mô hình cải thiện ở những cặp nhãn nào. Ma trận nhầm lẫn chứng minh trực tiếp rằng kiến trúc đề xuất giải quyết đúng các cặp thực thể dễ nhầm lẫn ngữ nghĩa nhất, chứ không chỉ cải thiện trên các từ nền dễ đoán.*
> * *Cụ thể trên CORD, lỗi phổ biến nhất là nhầm dòng món phụ thụt lề (`MENU_SUB`) thành món chính (`MENU_MAIN`) đã giảm tới **32%** (từ 13.0% xuống **8.8%**), đồng thời triệt tiêu hoàn toàn hiện tượng nhầm dòng tổng tiền sang món ăn về **0.0%**.*
> * *Trên FUNSD, mô hình giảm rõ rệt lỗi bỏ sót câu trả lời và nhầm lẫn giữa câu hỏi - câu trả lời, đưa độ khớp thực thể chính xác tuyệt đối trên bản `large` lên **93.67%**."*

---

## Slide 18 - Độ Chính Xác Theo Vị Trí Chuỗi Tài Liệu - Positional Sequence Accuracy (Mục 4.5.2)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 18 - Đồ thị độ chính xác theo 4 tứ phân vị chuỗi Q1-Q4 (bên trái) + ý nghĩa đóng góp (bên phải).]**
>
> *"Slide 18 trình bày đóng góp của **Mục 4.5.2 - Độ chính xác theo vị trí chuỗi tài liệu (`Q1` đến `Q4`)**:*
> * *Phân tích này chỉ ra **vị trí nào trên trang tài liệu gây khó khăn nhất cho mô hình**: trên biểu mẫu hành chính FUNSD, độ chính xác có dạng hình chữ U - phần tiêu đề đầu trang (`Q1`) và phần chữ ký cuối trang (`Q4`) có cấu trúc ổn định nên độ chính xác cao, trong khi phần thân giữa trang (`Q2`-`Q3`) chứa bảng biểu nhiều cột dày đặc là vùng thách thức nhất.*
> * *Trên biên lai CORD, kết quả chứng minh mô hình đầy đủ bản `base` nâng cao độ chính xác đồng đều xuyên suốt từ đầu đến cuối hóa đơn (`Q1` đến `Q3`), đạt mức tiệm cận với mô hình `large` gốc và nâng tỷ lệ trích xuất đúng trọn vẹn cả hóa đơn lên **82.00%**."*

---

## Slide 19 - Khảo Sát Độ Nhạy Siêu Tham Số - Hyperparameter Sensitivity (Mục 4.7)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 19 - Đồ thị 6 khung quét độ nhạy 3 siêu tham số trên FUNSD và CORD (bên trái) + ý nghĩa đóng góp (bên phải).]**
>
> *"Slide 19 tổng hợp **Mục 4.7 - Khảo sát độ nhạy siêu tham số** đối với trọng số ranh giới $\lambda_{\text{bound}}$, trọng số tương phản $\lambda_{\text{cont}}$ và nhiệt độ $\tau$ trình bày song song cho cả FUNSD và CORD:*
> * *Ý nghĩa quan trọng nhất của mục này là **chứng minh tính bền vững khi triển khai thực tế**: 100% các cấu hình trọng số được thử nghiệm trên cả hai bộ dữ liệu đều vượt trên mô hình cơ sở, nghĩa là hiệu quả của phương pháp không phụ thuộc vào việc tinh chỉnh siêu tham số may rủi.*
> * *Đồng thời, khảo sát xác lập quy tắc chọn tham số rõ ràng theo đặc thù miền tài liệu: $\lambda_{\text{bound}}$ đạt vùng tối ưu rộng quanh $0.10$-$0.20$; biểu mẫu quét nhiều nhiễu dung nạp tốt trọng số tương phản lớn, trong khi biên lai dày đặc phù hợp với trọng số tương phản nhẹ ($0.002$-$0.015$); còn nhiệt độ $\tau$ gần như bất biến trên toàn dải rộng gấp 6 lần."*

---

## Slide 20 - Hiệu Quả Ít Dữ Liệu & Phân Tích Theo Độ Dài Thực Thể (Mục 4.8)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 20 - Biểu đồ Few-Shot và độ dài thực thể 1 đến 7+ token (bên trái) + ý nghĩa đóng góp (bên phải).]**
>
> *"Slide 20 tóm tắt hai kết quả ứng dụng thực tiễn ở **Mục 4.8**:*
> * *Thứ nhất, **thử nghiệm ít dữ liệu (Few-Shot)** chứng minh giá trị tiết kiệm chi phí gán nhãn: chỉ với **25% dữ liệu huấn luyện** (37 biểu mẫu), các tri thức tiên nghiệm về dòng, cột và phân đoạn giúp mô hình tăng vọt **+5.74% F1** so với baseline ($81.95\% \to 87.69\%$).*
> * *Thứ hai, **phân tích theo độ dài thực thể** chứng minh khả năng khắc phục triệt để lỗi đứt gãy thực thể dài: ở nhóm thực thể dài từ **7 token trở lên** trên CORD - nơi baseline sụt giảm mạnh xuống chỉ còn $69.05\%$ - mô hình đầy đủ đạt độ chính xác tuyệt đối **100.0%** trên cả 3 seed và giảm $61\%$ lỗi tách/gộp ranh giới."*

---

## Slide 21 - Tổng Quan Cấu Trúc Khóa Luận & Thống Kê Số Trang Chi Tiết

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 21 - Bảng thống kê số trang có tính / không tính hình bảng (bên trái) và thống kê số lượng hình vẽ, bảng biểu, bố cục chương Kết luận độc lập (bên phải).]**
>
> *"Dạ, ở Slide 21, em xin phép báo cáo tổng quan bố cục hoàn chỉnh và thống kê chi tiết số trang của quyển khóa luận tiếng Anh hiện tại:*
> * *Về mặt bố cục trình bày: Phần **Conclusion (Kết luận)** đã được tách thành một phần độc lập không đánh số chương (tương tự như Preface và Abstract), bao gồm Tóm tắt đóng góp, Hạn chế và Hướng phát triển; các tiêu đề mục được rút gọn súc tích, bảng cắt giảm được tách riêng theo quy mô `base` và `large`, và toàn bộ quyển không còn bất kỳ lỗi tràn lề nào.*
> * *Về thống kê hình ảnh và bảng biểu: Toàn khóa luận có tổng cộng **23 thành phần trực quan và bảng biểu**, gồm **2 sơ đồ kiến trúc** (Chương 2 & 3), **9 biểu đồ/đồ thị thực nghiệm** (Chương 4, chiếm khoảng 5.1 trang chiều dọc) và **12 bảng số liệu/thuật ngữ** (gồm 11 bảng kết quả ở Chương 4 chiếm khoảng 4.6 trang và 1 bảng danh mục từ viết tắt 2 trang).*
> * *Về tổng số trang khi tính và không tính các thành phần trực quan (hình vẽ, bảng biểu, sơ đồ, đồ thị):*
>   * *Xét riêng **phần nội dung cốt lõi của khóa luận** (từ Mở đầu Preface, Chương 1-4 đến Kết luận, không tính phần thủ tục đầu quyển và Tài liệu tham khảo): quyển dày **39 trang** khi tính đầy đủ hình bảng, và còn **28 trang** văn bản & công thức thuần túy khi không tính hình bảng (riêng Chương 4 gồm 17 trang tổng cộng, trong đó 7 trang là văn bản phân tích và 10 trang là biểu đồ & bảng số liệu).*
>   * *Xét **toàn bộ file PDF hoàn chỉnh** (từ trang bìa đến hết Tài liệu tham khảo): tổng cộng là **55 trang** khi tính đầy đủ hình bảng, sơ đồ và danh mục, và tương ứng **39 trang** khi chỉ tính phần văn bản thuần túy không bao gồm các hình vẽ, bảng biểu, sơ đồ và danh mục hình/bảng."*

---

## Slide 22 - Lời Cảm Ơn & Kết Thúc Báo Cáo

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 22 - Màn hình "Thank You!" kèm thông tin Sinh viên thực hiện và Giảng viên hướng dẫn.]**
>
> *"Dạ, trên đây là phần tóm tắt các kết quả bổ sung, ý nghĩa đóng góp đối với khóa luận cũng như thống kê chi tiết dung lượng bản thảo hiện tại.*
>
> *Em xin chân thành cảm ơn cô Trang đã lắng nghe, em rất mong nhận được thêm ý kiến góp ý của cô để hoàn thiện quyển khóa luận tốt nhất ạ!"*
