# Kịch Bản Báo Cáo Tiến Độ Tuần (Weekly Report - 21 Slides)

* **Tên đề tài (Tiếng Anh):** *Hierarchical Layout Encoding and Segment Context Modeling for Key Information Extraction*
* **Tên đề tài (Tiếng Việt):** *Mã hóa bố cục phân cấp và Mô hình hóa ngữ cảnh phân đoạn cho Bài toán trích xuất thông tin chính*
* **Người trình bày:** Phạm Nhật Minh (MSSV: 21020651 - Lớp: QH-2021-I/CQ - Ngành: Hệ thống thông tin)
* **Giảng viên hướng dẫn:** TS. Phạm Thị Quỳnh Trang (Khoa Công nghệ thông tin, Trường Đại học Công nghệ - ĐHQGHN)
* **Slide trình chiếu:** [`weekly_update_slides.pdf`](file:///c:/Users/nhatm/.gemini/antigravity/scratch/layoutlmv3-1/thesis/presentation/weekly_update_slides.pdf) | [`weekly_update_slides.pptx`](file:///c:/Users/nhatm/.gemini/antigravity/scratch/layoutlmv3-1/thesis/presentation/weekly_update_slides.pptx)
* **Phong cách:** Tự nhiên, súc tích, trung thực khoa học và lễ phép với cô hướng dẫn, bám sát toàn bộ **53 ô thực nghiệm (159 lượt huấn luyện 3-seed)** thực tế vừa hoàn tất trên hệ thống 2× NVIDIA CMP 170HX (Contrastive v2, Ma trận nhầm lẫn Confusion Matrix, Độ chính xác theo vị trí chuỗi Sequence Accuracy, Quét độ nhạy 35 cấu hình, Few-Shot, Thực thể dài 7+ token và Đo độ trễ/VRAM).

---

## Slide 1 - Trang Bìa (Title Slide)

> **[Chỉ dẫn trình chiếu: Mở Slide 1 - Hiển thị tên đề tài chính thức "Hierarchical Layout Encoding and Segment Context Modeling for Key Information Extraction", Người trình bày Phạm Nhật Minh và Giảng viên hướng dẫn TS. Phạm Thị Quỳnh Trang.]**
>
> *"Dạ em chào cô Trang ạ. Hôm nay em xin phép được báo cáo với cô toàn bộ kết quả thực nghiệm thực tế vừa hoàn tất theo đúng các góp ý của cô tuần trước cho đề tài: **'Mã hóa bố cục phân cấp và Mô hình hóa ngữ cảnh phân đoạn cho Bài toán trích xuất thông tin chính'** (*Hierarchical Layout Encoding and Segment Context Modeling for Key Information Extraction*).*
>
> *Sau khi giữ nguyên phần tổng quan kiến trúc 4 thành phần kèm ví dụ trực quan (Slide 2 đến Slide 14), em đã thay toàn bộ số liệu bằng **53 cấu hình thực nghiệm thực tế (159 lượt chạy 3-seed `{42, 123, 1993}`)** mới nhất (Slide 15 đến Slide 20): bao gồm phiên bản nâng cấp **Contrastive v2** thực sự cải thiện hiệu năng trên cả FUNSD lẫn CORD, bảng loại trừ cắt giảm trung thực, **Ma trận nhầm lẫn (Confusion Matrix)**, **Độ chính xác theo chuỗi (Accuracy Across Sequence Task)**, **35 cấu hình quét trọng số siêu tham số ($\lambda_{\text{bound}}, \lambda_{\text{cont}}, \tau$)**, đánh giá Few-Shot, thực thể dài $7+$ token và đo độ trễ/VRAM phần cứng ạ."*

---

## Slide 2 — Sơ Đồ Kiến Trúc Tổng Thể (Model Architecture)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 2 — Toàn bộ khung hình hiển thị sơ đồ kiến trúc tổng thể với dải tiêu đề dọc "Model Architecture" bên trái.]**
>
> *"Dạ, ở Slide 2 là sơ đồ kiến trúc tổng thể của mô hình LayoutLMv3 tăng cường nhận thức về mặt cấu trúc mà em đề xuất.*
>
> *Nhằm khắc phục 3 hạn chế chính của khâu tinh chỉnh ở cấp độ token — gồm: (1) khó khăn khi xác định tọa độ cột văn bản do chỉ dùng vị trí phẳng $(x_0, y_0, x_1, y_1)$, (2) hiện tượng nhiễu nhãn và đứt gãy cặp khóa - giá trị do các từ được xử lí rời rạc, và (3) hiện tượng tràn ranh giới khi các thực thể nằm cạnh nhau trên cùng một dòng bị gộp làm một — mô hình tích hợp 4 thành phần bổ trợ:*
> 1. *Ở đầu vào: **Xử lí mã hóa vị trí phân cấp (HPE - Hierarchical Position Encoding)** bổ sung cho token thông tin vị trí theo dòng, theo cột và theo khối trước khi đi vào mạng khung **LayoutLMv3 Multimodal Backbone**.*
> 2. *Ở đầu ra mạng khung: **Mô-đun phân đoạn ngữ cảnh (SCM - Segment Context Module)** gộp trung bình các biểu diễn token theo từng dòng, mô hình hóa thứ tự đọc trong ngữ cảnh rồi truyền nhận thức chung về phân đoạn (segment consensus) và chỉ báo điểm bắt đầu đoạn (segment-onset indicator) về từng token.*
> 3. *Trong quá trình huấn luyện: Mô hình tối ưu đồng thời phân loại token với hai hàm mất mát phụ trợ là **Hàm mất mát ranh giới nội dòng ($\mathcal{L}_{\text{bound}}$)** và **Hàm mất mát tương phản đa phương thức ($\mathcal{L}_{\text{cont}}$)**. Cả hai nhánh mất mát phụ trợ này chỉ hoạt động khi huấn luyện, hoàn toàn không làm tăng độ trễ suy luận khi kiểm thử."*

---

## Slide 3 — Hierarchical Position Encoding (HPE) — Ví Dụ 1: FUNSD (Biểu Mẫu Nhiều Cột)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 3 — Bên trái là khối HPE trích từ kiến trúc, bên phải là cơ chế hoạt động và ví dụ thực tế trên biểu mẫu FUNSD nhiều cột.]**
>
> *"Dạ, đi vào thành phần thứ nhất ở Slide 3 là **Mã hóa vị trí phân cấp (HPE)**.*
>
> *Về mặt cơ chế bên trong, HPE gom cụm các hộp bao từ OCR để gán cho mỗi token 3 chỉ số cấu trúc rời rạc: chỉ số dòng đọc ($id_l$), chỉ số cột dọc ($id_c$) và chỉ số khối cục bộ ($id_b$), sau đó nhúng và chiếu vào không gian ẩn của token trước tầng tự chú ý.*
>
> *Trên ví dụ biểu mẫu FUNSD nhiều cột ở góc dưới bên phải:*
> * *Khi không có HPE, số fax ở cột trái và số điện thoại ở cột phải có cùng tung độ $y$, nên cơ chế tự chú ý dễ bị nhập nhằng và ghép chéo nhãn giữa hai cột.*
> * *Khi có HPE, chỉ số cột ($id_c$) phân tách rạch ròi cột 1 và cột 2, giúp mô hình gắn đúng từng khóa với giá trị nằm trong cùng cột tương ứng."*

---

## Slide 4 — Hierarchical Position Encoding (HPE) — Ví Dụ 2: CORD (Hóa Đơn Nhiều Dòng)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 4 — Giữ khối HPE bên trái, hiển thị ví dụ hóa đơn bán lẻ CORD nhiều dòng bên phải.]**
>
> *"Sang Slide 4 là ví dụ thứ hai của HPE trên biên lai bán lẻ CORD có nhiều dòng món ăn xếp chồng sát nhau:*
> * *Về cơ chế: HPE mã hóa chỉ số dòng ($id_l$) và khối ($id_b$) trực tiếp vào biểu diễn token, giữ vững thứ tự đọc theo hàng ngang.*
> * *Trên biên lai thực tế: Khi biên lai bị nghiêng hoặc chụp qua camera điện thoại, nếu thiếu chỉ số dòng của HPE thì đơn giá ở dòng dưới rất dễ bị gắn nhầm vào tên món ở dòng trên. Nhờ có HPE, các token cùng một dòng chia sẻ chung chỉ số dòng, khóa chặt từng mức giá với đúng mặt hàng của dòng đó."*

---

## Slide 5 — LayoutLMv3 Multimodal Backbone — Ví Dụ 1: FUNSD (Tiêu Đề & Con Dấu)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 5 — Khối LayoutLMv3 Multimodal Backbone bên trái và ví dụ tiêu đề biểu mẫu FUNSD bên phải.]**
>
> *"Slide 5 minh họa vai trò của **Mạng khung đa phương thức LayoutLMv3 (Multimodal Backbone)**.*
>
> *Bên trong mạng khung, các token văn bản BPE, tọa độ hộp bao hai chiều và 196 mảnh hình ảnh (visual patches kích thước $16 \times 16$) được kết hợp đồng thời trong một chuỗi tự chú ý thống nhất kèm độ lệch vị trí tương đối 2D.*
>
> *Ở ví dụ 1 trên biểu mẫu FUNSD:*
> * *Khi bản quét bị mờ hoặc có dấu mộc đè lên chữ khiến OCR nhận diện thiếu nét, nếu chỉ dựa vào văn bản thuần túy thì mô hình dễ gán nhầm phần tiêu đề thành nhãn nhiễu (`OTHER`).*
> * *Khi kết hợp đặc trưng mảnh hình ảnh, mạng khung nhận diện được bố cục chữ in lớn và con dấu ở đầu trang để khôi phục chính xác nhãn `HEADER`."*

---

## Slide 6 — LayoutLMv3 Multimodal Backbone — Ví Dụ 2: CORD (Tổng Tiền In Đậm)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 6 — Khối Backbone bên trái và ví dụ dòng tổng tiền trên biên lai CORD bên phải.]**
>
> *"Ở Slide 6 là ví dụ thứ hai của mạng khung đa phương thức trên biên lai CORD:*
> * *Về cơ chế: Các mảnh hình ảnh cung cấp tín hiệu thị giác trực tiếp về kích thước phông chữ, độ in đậm và khoảng cách trình bày.*
> * *Trên biên lai thực tế: Chuỗi số `40,000` nếu chỉ xét về mặt ký tự văn bản thì không khác gì đơn giá của một món ăn thông thường. Nhờ thông tin thị giác từ mảnh hình ảnh nhận biết đây là dòng chữ in đậm cỡ lớn ở cuối hóa đơn, mô hình phân biệt chính xác đây là trường tổng tiền thanh toán (`total.total_price`)."*

---

## Slide 7 — Segment Context Module (SCM) — Ví Dụ 1: FUNSD (Chống Nhiễu Nhãn Nội Đoạn)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 7 — Khối SCM bên trái và ví dụ câu hỏi dài trên biểu mẫu FUNSD bên phải.]**
>
> *"Chuyển sang Slide 7 là thành phần thứ hai và cũng là mô-đun quan trọng nhất của kiến trúc đề xuất: **Mô-đun phân đoạn ngữ cảnh (SCM - Segment Context Module)**.*
>
> *Về mặt cơ chế, SCM gộp trung bình (mean-pooling) các biểu diễn token theo từng dòng để tạo vector phân đoạn, đưa qua tầng Transformer gắn cổng dư ReZero để mô hình hóa thứ tự đọc và ngữ cảnh liên dòng trên toàn trang, sau đó truyền nhận thức chung về phân đoạn (segment consensus) kết hợp cùng vector báo hiệu điểm bắt đầu đoạn (segment-onset indicator) về từng token.*
>
> *Ở ví dụ 1 trên FUNSD:*
> * *Khi không có SCM, một trường văn bản dài nhiều từ như `NUMBER OF PAGES INCLUDING COVER SHEET:` thường bị hiện tượng nhiễu nhãn (label jitter) — các từ con trong cùng một dòng bị phân mảnh thành nhiều nhãn khác nhau.*
> * *Khi có SCM, sự đồng thuận ở cấp phân đoạn giúp toàn bộ các từ trong dòng nhận nhãn nhất quán, đồng thời chỉ báo điểm đầu đoạn giúp phân biệt chính xác token mở đầu `B-` và các token tiếp nối `I-`."*

---

## Slide 8 — Segment Context Module (SCM) — Ví Dụ 2: CORD (Liên Kết Cặp Khóa - Giá Trị)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 8 — Khối SCM bên trái và ví dụ các con số thanh toán trên biên lai CORD bên phải.]**
>
> *"Slide 8 là ví dụ thứ hai của SCM trên biên lai CORD:*
> * *Về cơ chế: Cơ chế tự chú ý hai chiều ở cấp độ phân đoạn trong SCM truyền ngữ nghĩa từ các phân đoạn đóng vai trò là khóa (key) sang các phân đoạn đóng vai trò là giá trị (value).*
> * *Trên biên lai thực tế: Ba con số `46,000`, `50,000` và `4,000` đứng riêng lẻ ở cột bên phải không mang từ khóa nhận diện nội tại. Nhờ SCM truyền ngữ cảnh từ các phân đoạn khóa bên trái (`TOTAL`, `CASH`, `CHANGE`), mô hình gắn chính xác từng con số với nhãn tổng tiền, tiền mặt khách đưa và tiền thừa trả lại."*

---

## Slide 9 — Intra-Line Boundary Loss ($\mathcal{L}_{\text{bound}}$) — Ví Dụ 1: FUNSD (Tách Khóa - Giá Trị Cùng Dòng)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 9 — Khối Intra-Line Boundary Loss bên trái và ví dụ dòng `TO: George Baroody` trên FUNSD bên phải.]**
>
> *"Sang Slide 9 là thành phần thứ ba: **Hàm mất mát ranh giới nội dòng (Intra-Line Boundary Loss - $\mathcal{L}_{\text{bound}}$)**.*
>
> *Về cơ chế, trong quá trình huấn luyện, mô hình kiểm tra tất cả các cặp token liên tiếp $(i, i+1)$ nằm trên cùng một dòng đọc thông qua một bộ phân loại chuyển tiếp MLP hai lớp nhẹ (với trọng số tối ưu $\lambda_{\text{bound}} = 0.10$) nhằm phát hiện điểm cắt nơi nhãn thực thể thay đổi.*
>
> *Ở ví dụ 1 trên biểu mẫu FUNSD:*
> * *Trên các dòng biểu mẫu in liền như `TO: George Baroody`, nhãn trường (`QUESTION`) và giá trị điền vào (`ANSWER`) nằm sát cạnh nhau trên cùng một dòng ngang. Mô hình cơ sở rất dễ bị tràn ranh giới (boundary bleeding) và gộp cả hai thành một thực thể duy nhất.*
> * *Khi có $\mathcal{L}_{\text{bound}}$, mô hình được giám sát trực tiếp tại điểm chuyển tiếp giữa dấu hai chấm và tên người, tạo ra nhát cắt sắc nét tách riêng hai thực thể."*

---

## Slide 10 — Intra-Line Boundary Loss ($\mathcal{L}_{\text{bound}}$) — Ví Dụ 2: CORD (Tách Số Lượng, Tên Món, Đơn Giá)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 10 — Khối Boundary Loss bên trái và ví dụ dòng món ăn dày đặc trên CORD bên phải.]**
>
> *"Slide 10 minh họa ví dụ thứ hai của $\mathcal{L}_{\text{bound}}$ trên biên lai CORD:*
> * *Trên các dòng hóa đơn dày đặc chứa liên tiếp số lượng `[1]`, tên món `[TWIST STRAWBERRY DONUT]` và thành tiền `[10,000]` trên cùng một hàng ngang, nếu không có giám sát ranh giới nội dòng thì mô hình thường gộp nhầm số lượng vào tên món.*
> * *Hàm mất mát ranh giới $\mathcal{L}_{\text{bound}}$ phạt trực tiếp các điểm chuyển tiếp bị mờ, giúp tách độc lập và chính xác cả 3 thực thể trên cùng một dòng mà không tốn thêm bất kỳ chi phí tính toán nào khi suy luận."*

---

## Slide 11 — Cross-Modal Contrastive Loss ($\mathcal{L}_{\text{cont}}$) — Ví Dụ 1: CORD (Chống Nhiễu Hình Mờ Nền)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 11 — Khối Cross-Modal Contrastive Loss bên trái và ví dụ biên lai CORD có watermark nền bên phải.]**
>
> *"Slide 11 trình bày thành phần thứ tư: **Hàm mất mát tương phản đa phương thức (Cross-Modal Contrastive Loss - $\mathcal{L}_{\text{cont}}$)** đã được hiệu chỉnh.*
>
> *Về mặt kỹ thuật, một phát hiện quan trọng trong quá trình thực nghiệm của em là nếu áp dụng đối chiếu tương phản hai chiều trực tiếp lên trạng thái sau SCM với nhiệt độ quá gắt ($\tau = 0.07$), gradient hình ảnh nhiễu sẽ xung đột với bộ phân loại phân đoạn. Để khắc phục, em tách nhánh $\mathcal{L}_{\text{cont}}$ về căn chỉnh các biểu diễn token **trước SCM** (pre-SCM) với các mảnh hình ảnh đã **ngắt lan truyền gradient (detached)** thông qua hàm mất mát tương phản nhãn mềm theo độ phủ không gian ở nhiệt độ hiệu chỉnh $\tau = 0.10$.*
>
> *Trên biên lai CORD có hình mờ nền (watermark) ở góc dưới bên phải, $\mathcal{L}_{\text{cont}}$ giúp neo chặt biểu diễn token vào đúng đặc trưng chữ in thực tế và đẩy lùi nhiễu họa tiết chìm ở phông nền."*

---

## Slide 12 — Cross-Modal Contrastive Loss ($\mathcal{L}_{\text{cont}}$) — Ví Dụ 2: FUNSD (Chống Nhiễu Lề Quét & Lỗ Bấm)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 12 — Khối Contrastive Loss bên trái và ví dụ biểu mẫu FUNSD có vết bấm lỗ/vệt đen mép quét bên phải.]**
>
> *"Slide 12 là ví dụ thứ hai của $\mathcal{L}_{\text{cont}}$ trên biểu mẫu quét FUNSD:*
> * *Các tài liệu hành chính quét thực tế thường xuất hiện vệt đen ở mép quét hoặc vết đục lỗ đóng gáy ở lề trang. Nếu không có ràng buộc tương phản theo độ phủ không gian, các token ở đầu dòng dễ bị thu hút sự chú ý giả về phía các mảnh ảnh tối ở lề.*
> * *Nhờ $\mathcal{L}_{\text{cont}}$ chỉ gán trọng số dương cho các mảnh hình ảnh thực sự giao cắt với hộp bao của từ, các mảnh ảnh nhiễu ở lề bị đẩy ra xa trong không gian biểu diễn, giữ cho đặc trưng đa phương thức luôn sạch và ổn định."*

---

## Slide 13 — Multi-Task Training Objective — Ví Dụ 1: FUNSD (Tối Ưu Đa Nhiệm Toàn Biểu Mẫu)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 13 — Khối Multi-Task Training Objective bên trái và kết quả dự đoán toàn trang FUNSD bên phải.]**
>
> *"Slide 13 tổng hợp **Hàm mục tiêu huấn luyện đa nhiệm (Multi-Task Training Objective)**:*
> $$\mathcal{L}_{\text{total}} = \mathcal{L}_{\text{CE}} + \lambda_{\text{bound}}\mathcal{L}_{\text{bound}} + \lambda_{\text{cont}}\mathcal{L}_{\text{cont}}$$
> *Trong đó cả ba thành phần mất mát được tối ưu đồng thời trong một lượt lan truyền ngược duy nhất khi huấn luyện, và hai nhánh phụ trợ được gỡ bỏ hoàn toàn khi kiểm thử.*
>
> *Trên biểu mẫu FUNSD phức tạp ở hình bên phải, sự kết hợp đồng bộ của cả 4 thành phần giúp khắc phục toàn bộ các lỗi gán sai tiêu đề và gộp nhãn câu hỏi - câu trả lời của mô hình LayoutLMv3 gốc."*

---

## Slide 14 — Multi-Task Training Objective — Ví Dụ 2: CORD (Trích Xuất Hoàn Hảo Biên Lai)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 14 — Khối Multi-Task Objective bên trái và đối sánh dự đoán trên biên lai CORD bên phải.]**
>
> *"Slide 14 minh họa hiệu quả tổng hợp của hàm mục tiêu đa nhiệm trên biên lai bán lẻ CORD:*
> * *Trong khi mô hình cơ sở (bên trái) bị nhầm lẫn giữa trường số lượng, tổng tiền và tiền thừa (đánh dấu màu đỏ), kiến trúc 4 thành phần đề xuất (bên phải) phân tách và phân loại chính xác $100\%$ toàn bộ các trường thông tin trên biên lai."*

---

## Slide 15 - Kết Quả Thực Nghiệm Chính: Contrastive v2 (3 Seeds, 53 Ô Thực Nghiệm)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 15 - Bảng kết quả thực nghiệm thực tế qua 3 seed `{42, 123, 1993}` trên cả 4 kịch bản `FUNSD/CORD` × `base/large` cùng kết quả kiểm tra bổ sung trên `CORD-large`.]**
>
> *"Dạ, từ Slide 15 đến Slide 20 là toàn bộ các kết quả thực nghiệm thực tế mới nhất em vừa chạy hoàn tất 53 ô thực nghiệm (159 lượt chạy 3-seed) trên hệ thống 2× NVIDIA CMP 170HX.*
>
> *Để giải quyết điểm yếu của Contrastive v1 (chiếu tuyến tính đơn lớp + mặt nạ nhị phân từng hơi thấp hơn mô hình 3 thành phần trên CORD), em đã nâng cấp lên **Contrastive v2 (`sup10`)**: dùng bộ chiếu MLP 2 tầng với tốc độ học riêng `1e-4`, độ phủ diện tích liên tục 2D IoA ($\tau = 0.10$), khởi động tuyến tính 15% và bổ sung **Học tương phản có giám sát theo loại thực thể (FP32 SupCon, $\gamma_{\text{sup}} = 1.00$)**:*
> 1. *Trên **FUNSD**: Bản `base` tăng từ $90.22 \pm 0.57\%$ lên **$91.72 \pm 0.22\%$** (**$+1.50\%$**, vượt cả `large` baseline $91.56\%$ dù ít hơn $2.7\times$ tham số); bản `large` vượt mốc $93\%$ đạt **$93.05 \pm 0.19\%$** (**$+1.49\%$** so với baseline và **$+0.45\%$** so với bản 3 thành phần $92.60\%$).*
> 2. *Trên **CORD-base**: Contrastive v2 đạt **$97.01 \pm 0.22\%$** (**$+0.74\%$** so với baseline $96.27\%$, vượt bản 3 thành phần $96.99\%$), đồng thời nâng độ khớp tuyệt đối toàn hóa đơn (Document Exact Match) lên **$82.00\%$ ($+2.67\%$)**.*
> 3. *Trên **CORD-large**: Bản 3 thành phần đạt ngưỡng rất cao $97.49 \pm 0.25\%$, còn Contrastive v2 ($\lambda_{\text{cont}} = 0.015$) đạt **$97.29 \pm 0.07\%$** ($+0.35\%$ so với baseline, vượt bản v1 $97.19\%$ và **giảm $6.4\times$ độ lệch chuẩn** từ $0.45\%$ xuống $0.07\%$). Em cũng đã chạy bổ sung 2 trọng số nhẹ hơn ($\lambda = 0.002 \to 97.21\%$ và $\lambda = 0.005 \to 97.16\%$) và xác nhận $\lambda = 0.015$ là điểm hoạt động tối ưu của nhánh tương phản trên bản lớn."*

---

## Slide 16 - Nghiên Cứu Cắt Giảm Trung Thực (Leave-One-Out Ablation) & Phân Tích Lỗi Ranh Giới

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 16 - Biểu đồ cắt giảm trung thực trên FUNSD-Large (bên trái) và Bảng phân tích giảm lỗi ranh giới trên cả FUNSD và CORD (bên phải).]**
>
> *"Slide 16 trình bày số liệu cắt giảm thành phần trung thực từ cả hai đợt thực nghiệm:*
> * *Khi loại bỏ **SCM (thanh màu đỏ)**, hiệu năng sụt giảm nghiêm trọng nhất trên mọi bộ dữ liệu và quy mô: giảm **$-1.44\%$** trên FUNSD-large (xuống $91.01\%$, thấp hơn cả baseline) và **$-1.22\%$** trên FUNSD-base (xuống $90.36\%$), khẳng định SCM là mô-đun cốt lõi nhất.*
> * *Đáng chú ý, trong khi phiên bản Contrastive v1 cũ ($92.40\%$) thấp hơn nhẹ so với bản 3 thành phần ($92.45\%$) và `w/o HPE` ($92.69\%$), phiên bản nâng cấp **Contrastive v2 đạt $93.05\%$** — vượt lên trên toàn bộ mọi cấu hình cắt giảm độc lập.*
> * *Bên phải là thống kê lỗi ranh giới thực tế: lỗi tràn/gộp ranh giới giảm **$82.6\%$** trên FUNSD ($23 \to 4$) và giảm **$61.0\%$ đến $61.7\%$** qua 3 seed trên CORD ($7.7 \to 3.0$ trên `base`, $6.0 \to 2.3$ trên `large`). Phân tích theo lớp trên FUNSD-large cũng cho thấy lớp khó nhất là `Header` tăng vọt **$+5.61\%$** (lên $72.27\%$), `Question` lên $94.02\%$ và `Answer` lên $94.84\%$."*

---

## Slide 17 - Chẩn Đoán Ma Trận Nhầm Lẫn (Confusion Matrix - FUNSD & CORD)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 17 - Hai biểu đồ Ma trận nhầm lẫn chuẩn hóa theo hàng qua 3 seed trên FUNSD (trái) và CORD (phải).]**
>
> *"Theo góp ý của cô về phân tích **Confusion Matrix**, Slide 17 hiển thị ma trận nhầm lẫn thực tế trung bình 3 seed trên cả FUNSD và CORD:*
> * *Trên **CORD (bên phải)**, lỗi lớn nhất của mọi mô hình là nhầm giữa món phụ (`MENU_SUB`) và món chính (`MENU_MAIN`). Nhờ thành phần SupCon của Contrastive v2, tỉ lệ nhầm `MENU_SUB -> MENU_MAIN` đã giảm **32%** trên `base` (từ $12.99\%$ xuống còn **$8.76\%$**, nâng độ phủ `MENU_SUB` từ $87.0\%$ lên **$91.2\%$**) và giảm từ $7.63\%$ xuống **$6.21\%$** trên `large`, đồng thời triệt tiêu hoàn toàn lỗi rò rỉ từ `SUB_TOTAL/TOTAL` sang `MENU_MAIN` về **$0.0\%$**.*
> * *Trên **FUNSD (bên trái)**, Contrastive v2 giảm lỗi bỏ sót `ANSWER -> O` từ $8.91\%$ xuống $7.46\%$, giảm nhầm `QUESTION -> ANSWER` từ $4.58\%$ xuống $3.89\%$ và nâng độ khớp thực thể chính xác (Entity Exact Match) của bản `large` lên **$93.67\%$**."*

---

## Slide 18 - Độ Chính Xác Theo Chuỗi (Accuracy Across Sequence Task & Tứ Phân Vị Q1-Q4)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 18 - Biểu đồ độ chính xác theo tứ phân vị vị trí chuỗi `Q1-Q4` (trái) và bảng tổng hợp các chỉ số độ chính xác chuỗi (phải).]**
>
> *"Slide 18 trả lời từ khóa thứ hai cô gợi ý là **Accuracy Across Sequence Task** — đánh giá độ chính xác không chỉ ở tổng F1 mà trên toàn bộ tiến trình chuỗi tài liệu (Token Accuracy, Entity Exact Match, Document Exact Match và 4 tứ phân vị vị trí `Q1: 0-25%` đến `Q4: 75-100%`):*
> * *Trên biểu mẫu **FUNSD**, các mô hình đều có đường cong chữ U: đầu trang (`Q1`, tiêu đề — đạt **$87.77\%$** với bản `large` Cv2) và cuối trang (`Q4`, chữ ký/ngày tháng) chính xác cao, còn vùng thân giữa nhiều cột (`Q2-Q3`) khó hơn.*
> * *Trên biên lai **CORD**, Contrastive v2 trên bản `base` vượt trội hoàn toàn cả baseline lẫn 3-module ở các vùng `Q1` (**$98.39\%$**), `Q2` (**$96.26\%$**) và `Q3` (**$98.62\%$**), tiệm cận sát mô hình `large` baseline, đồng thời nâng Token Accuracy từ $96.75\%$ lên **$97.40\%$** và toàn hóa đơn chính xác tuyệt đối lên **$82.00\%$**. Bản `large` Cv2 đạt đỉnh **$99.06\%$** tại vùng `Q3`."*

---

## Slide 19 - Mở Rộng Khảo Sát Độ Nhạy Siêu Tham Số (35 Cấu Hình × 3 Seed = 105 Lượt Chạy)

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 19 - Biểu đồ 6 đồ thị con quét 3 siêu tham số $\lambda_{\text{bound}}$, $\lambda_{\text{cont}}$ và $\tau$ trên cả FUNSD-base và CORD-base.]**
>
> *"Theo đề xuất của cô về việc thử thêm nhiều mức trọng số hơn, Slide 19 tổng hợp **35 ô quét siêu tham số × 3 seed = 105 lượt huấn luyện** đầy đủ trên cả FUNSD-base và CORD-base:*
> 1. *Trọng số ranh giới **$\lambda_{\text{bound}} \in [0.02, 0.30]$**: Trên FUNSD tạo đường cong chữ U ngược rõ rệt, đạt vùng tối ưu phẳng từ $0.10$ đến $0.20$ (đỉnh **$91.90\%$** tại $0.15$; Token Acc cao nhất $84.48\%$ tại $0.10$).*
> 2. *Trọng số tương phản **$\lambda_{\text{cont}} \in [0.002, 0.10]$**: Trên FUNSD bền vững qua dải rộng $50\times$, thậm chí đạt **$92.03 \pm 0.40\%$** tại $\lambda_{\text{cont}} = 0.10$. Trên CORD, vùng trọng số nhẹ **$0.002$–$0.015$** cho kết quả tốt và ổn định nhất (**$96.96\%$–$97.01\%$**, độ lệch chuẩn thấp tới $\pm 0.02\%$).*
> 3. *Nhiệt độ **$\tau \in [0.05, 0.30]$**: Gần như bất biến trên dải $6\times$ (chỉ dao động $0.08\%$ trên FUNSD và $0.18\%$ trên CORD), và **100% các điểm thử nghiệm đều vượt xa baseline**."*

---

## Slide 20 - Hiệu Quả Mẫu Ít Dữ Liệu (Few-Shot), Thực Thể Dài ($7+$ Token) & Đo Đạc Phần Cứng

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 20 - Bảng Few-Shot FUNSD và đo độ trễ/VRAM trên CMP 170HX (trái) + Bảng phân tầng độ dài thực thể 1 đến 7+ token trên CORD-base (phải).]**
>
> *"Slide 20 tổng hợp 3 thước đo triển khai thực tế:*
> 1. *Ở chế độ **ít dữ liệu (Few-Shot FUNSD-base)**: Chỉ với **25% dữ liệu (37 tài liệu)**, mô hình đề xuất vượt baseline tới **$+5.74\%$ F1** ($81.95\% \to 87.69\%$), và ở 50% dữ liệu vẫn giữ biên độ **$+3.22\%$**.*
> 2. *Về **phân tầng độ dài thực thể trên 1.309 thực thể CORD-base (3 seed)**: Trên nhóm thực thể dài **$7+$ token**, Contrastive v2 tạo bước nhảy ngoạn mục từ **$69.05\%$** (baseline) và **$75.00\%$** (3-module) lên mức tuyệt đối **$100.00 \pm 0.00\%$** trên cả 3 seed, đồng thời giảm $61\%$ lỗi tách/gộp ranh giới.*
> 3. *Về **độ trễ và bộ nhớ đo thực tế trên GPU CMP 170HX (FP16)**: Hai nhánh mất mát $\mathcal{L}_{\text{bound}}$ và $\mathcal{L}_{\text{cont}}$ được loại bỏ hoàn toàn khi suy luận; toàn bộ phần mở rộng HPE + SCM chỉ tăng thêm **$+2.21\text{ ms}$/tài liệu** ($31.24 \to 33.45\text{ ms}$) và **$+63\text{ MB}$ VRAM** trên bản `large` ($+2.59\text{ ms}$, $+43\text{ MB}$ trên `base`), giữ tốc độ thực tế 30–50 tài liệu/giây."*

---

## Slide 21 - Lời Cảm Ơn & Kết Thúc Báo Cáo

> **[Chỉ dẫn trình chiếu: Chuyển sang Slide 21 - Màn hình "Thank You!" kèm thông tin Sinh viên thực hiện Phạm Nhật Minh và Giảng viên hướng dẫn TS. Phạm Thị Quỳnh Trang.]**
>
> *"Dạ, trên đây là toàn bộ kết quả thực nghiệm thực tế 53 cấu hình (159 lượt chạy 3-seed) cùng các biểu đồ ma trận nhầm lẫn, độ chính xác theo chuỗi và độ nhạy siêu tham số mà em vừa cập nhật đồng bộ vào khóa luận, slide thuyết trình, Google Drive và GitHub.*
>
> *Em xin chân thành cảm ơn cô Trang đã lắng nghe và chỉ dẫn tận tình ạ!"*
