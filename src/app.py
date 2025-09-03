import re
import csv
import os
from collections import defaultdict
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

###############################################################################
# 데이터 로딩 / 파싱
###############################################################################

QTY_PATTERN = re.compile(r'(?P<qty>\d+)\s?(개|입|병|팩|캔|박스|box|ea)?', re.IGNORECASE)
MULT_PATTERN = re.compile(r'[*xX]\s?(?P<mul>\d+)')

class Product:
    def __init__(self, pid, name, synonyms, unit, box_size):
        self.id = pid
        self.name = name
        self.synonyms = [s.strip() for s in synonyms.split(";") if s.strip()] if synonyms else []
        self.unit = unit or "개"
        self.box_size = int(box_size) if (box_size and box_size.strip().isdigit()) else None

class ProductCatalog:
    def __init__(self):
        self.products = []            # list[Product]
        self.name_index = {}          # key(stripped text) -> product_id
        self.path = None              # loaded csv path (for optional save)

    def load_csv(self, path):
        self.products.clear()
        self.name_index.clear()
        self.path = path
        with open(path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                p = Product(
                    row.get("id","").strip(),
                    row.get("name","").strip(),
                    row.get("synonyms","").strip(),
                    row.get("unit","").strip(),
                    row.get("box_size","").strip(),
                )
                self.products.append(p)

        # 인덱스 구성: 대표명 + 동의어
        for p in self.products:
            for key in [p.name] + p.synonyms:
                k = key.replace(" ", "")
                if k:
                    self.name_index[k] = p.id

    def get(self, pid):
        for p in self.products:
            if p.id == pid:
                return p
        return None

    def all_display_names(self):
        return [p.name for p in self.products]

    def find_pid_by_display_name(self, display_name):
        for p in self.products:
            if p.name == display_name:
                return p.id
        return None

    def add_synonym(self, pid, new_synonym):
        p = self.get(pid)
        if not p:
            return
        if new_synonym not in p.synonyms:
            p.synonyms.append(new_synonym)
            self.name_index[new_synonym.replace(" ", "")] = pid

    def save_csv_with_synonyms(self):
        """동의어가 바뀌었을 때 원본 CSV에 반영(덮어쓰기)."""
        if not self.path:
            return False
        # 현재 구조대로 다시 씀
        fieldnames = ["id", "name", "synonyms", "unit", "box_size"]
        with open(self.path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for p in self.products:
                writer.writerow({
                    "id": p.id,
                    "name": p.name,
                    "synonyms": ";".join(p.synonyms),
                    "unit": p.unit,
                    "box_size": p.box_size if p.box_size is not None else ""
                })
        return True

def normalize(s: str) -> str:
    s = s.strip()
    s = re.sub(r'[^\S\r\n]+', ' ', s)  # 다중 공백 정리
    return s

def match_product_pid(line: str, catalog: ProductCatalog):
    key = line.replace(" ", "")
    # 길이가 긴 키워드 우선
    candidates = sorted(catalog.name_index.keys(), key=len, reverse=True)
    for k in candidates:
        if k in key:
            return catalog.name_index[k]
    return None

def parse_order_text(text: str, catalog: ProductCatalog):
    """
    text: 주문문 여러 줄
    return:
      results: list[dict] -> {"id","name","qty","unit"}
      unmatched_lines: list[str] (매칭 실패한 줄)
    """
    total = defaultdict(int)
    unmatched = []

    for raw in text.splitlines():
        line = normalize(raw)
        if not line:
            continue

        pid = match_product_pid(line, catalog)
        if not pid:
            unmatched.append(line)
            continue

        # 곱셈 패턴 (*3, x2 등)
        m_mul = MULT_PATTERN.search(line)
        mul = int(m_mul.group("mul")) if m_mul else 1

        # 수량 패턴 (10개, 24입, 2박스 등)
        qty = 0
        m_qty = QTY_PATTERN.findall(line)
        if m_qty:
            q = int(m_qty[-1][0])
            unit = (m_qty[-1][1] or "").lower()
            if unit in ["박스", "box"]:
                box_size = catalog.get(pid).box_size or 1
                qty = q * box_size
            else:
                qty = q

        qty *= mul
        total[pid] += qty

    results = []
    for pid, q in total.items():
        p = catalog.get(pid)
        results.append({"id": pid, "name": p.name, "qty": q, "unit": p.unit})

    results.sort(key=lambda x: x["name"])
    return results, unmatched

###############################################################################
# Tkinter UI
###############################################################################

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("주문 파서 (Tkinter)")
        self.geometry("980x680")
        self.catalog = ProductCatalog()
        self._build_ui()
        self._set_state(False)

    def _build_ui(self):
        # 상단 툴바
        toolbar = ttk.Frame(self)
        toolbar.pack(side=tk.TOP, fill=tk.X, padx=8, pady=6)

        self.btn_load = ttk.Button(toolbar, text="상품 CSV 열기", command=self.load_products)
        self.btn_load.pack(side=tk.LEFT, padx=4)

        self.lbl_csv = ttk.Label(toolbar, text="(products.csv 미로드)")
        self.lbl_csv.pack(side=tk.LEFT, padx=8)

        self.btn_save_syn = ttk.Button(toolbar, text="동의어 CSV에 반영", command=self.save_synonyms)
        self.btn_save_syn.pack(side=tk.RIGHT, padx=4)

        # 좌: 입력, 우: 결과
        paned = ttk.Panedwindow(self, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=6)

        # 좌측 입력 영역
        left = ttk.Frame(paned)
        paned.add(left, weight=1)

        lbl_in = ttk.Label(left, text="카톡 주문 텍스트 (붙여넣기):")
        lbl_in.pack(anchor="w")
        self.txt_input = tk.Text(left, height=18)
        self.txt_input.pack(fill=tk.BOTH, expand=True)
        self.btn_parse = ttk.Button(left, text="파싱 실행", command=self.run_parse)
        self.btn_parse.pack(pady=6)

        # 우측 결과 영역 (상: 합계표 / 하: 미매칭 라인)
        right = ttk.Frame(paned)
        paned.add(right, weight=1)

        # 결과 테이블
        res_frame = ttk.LabelFrame(right, text="품목별 합계")
        res_frame.pack(fill=tk.BOTH, expand=True)
        self.tree = ttk.Treeview(res_frame, columns=("id","name","qty","unit"), show="headings", height=10)
        self.tree.heading("id", text="ID")
        self.tree.heading("name", text="품목명")
        self.tree.heading("qty", text="수량")
        self.tree.heading("unit", text="단위")
        self.tree.column("id", width=140)
        self.tree.column("name", width=260)
        self.tree.column("qty", width=80, anchor="e")
        self.tree.column("unit", width=60, anchor="center")
        self.tree.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)

        btns = ttk.Frame(res_frame)
        btns.pack(fill=tk.X, pady=(0,6))
        self.btn_export = ttk.Button(btns, text="CSV로 내보내기", command=self.export_results)
        self.btn_export.pack(side=tk.LEFT, padx=4)

        # 미매칭 라인
        um_frame = ttk.LabelFrame(right, text="미매칭 줄 (더블클릭으로 동의어 등록)")
        um_frame.pack(fill=tk.BOTH, expand=True)
        self.um_list = tk.Listbox(um_frame, height=8)
        self.um_list.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.um_list.bind("<Double-1>", self.on_unmatched_double_click)

    def _set_state(self, enabled: bool):
        widgets = [self.txt_input, self.btn_parse, self.btn_export, self.um_list, self.btn_save_syn]
        for w in widgets:
            try:
                w.configure(state=("normal" if enabled else "disabled"))
            except tk.TclError:
                pass

    def load_products(self):
        path = filedialog.askopenfilename(
            title="상품 CSV 선택",
            filetypes=[("CSV Files","*.csv"), ("All Files","*.*")]
        )
        if not path:
            return
        try:
            self.catalog.load_csv(path)
            self.lbl_csv.config(text=f"로딩됨: {os.path.basename(path)} ({len(self.catalog.products)}종)")
            self._set_state(True)
            messagebox.showinfo("완료", "상품 마스터 로딩 완료!")
        except Exception as e:
            messagebox.showerror("에러", f"CSV 로딩 실패: {e}")

    def run_parse(self):
        text = self.txt_input.get("1.0", tk.END)
        if not text.strip():
            messagebox.showwarning("안내", "주문 텍스트를 입력하세요.")
            return
        if not self.catalog.products:
            messagebox.showwarning("안내", "먼저 상품 CSV를 로딩하세요.")
            return

        results, unmatched = parse_order_text(text, self.catalog)

        # 결과 테이블 갱신
        for row in self.tree.get_children():
            self.tree.delete(row)
        for r in results:
            self.tree.insert("", tk.END, values=(r["id"], r["name"], r["qty"], r["unit"]))

        # 미매칭 갱신
        self.um_list.delete(0, tk.END)
        for line in unmatched:
            self.um_list.insert(tk.END, line)

        if not results and not unmatched:
            messagebox.showinfo("결과", "파싱된 내용이 없습니다.")
        elif unmatched:
            messagebox.showinfo("결과", f"완료!\n미매칭 {len(unmatched)}줄이 있습니다. (더블클릭으로 동의어 등록 가능)")

    def export_results(self):
        if not self.tree.get_children():
            messagebox.showwarning("안내", "내보낼 결과가 없습니다.")
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV Files","*.csv")],
            title="결과 CSV 저장"
        )
        if not path:
            return

        fieldnames = ["id","name","qty","unit"]
        try:
            with open(path, "w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                for iid in self.tree.get_children():
                    id_, name, qty, unit = self.tree.item(iid, "values")
                    writer.writerow({"id": id_, "name": name, "qty": qty, "unit": unit})
            messagebox.showinfo("완료", "결과 CSV 저장 완료!")
        except Exception as e:
            messagebox.showerror("에러", f"저장 실패: {e}")

    def on_unmatched_double_click(self, event):
        selection = self.um_list.curselection()
        if not selection:
            return
        line = self.um_list.get(selection[0])
        # 매칭 등록 창
        self.open_add_synonym_dialog(line)

    def open_add_synonym_dialog(self, unmatched_line):
        dlg = tk.Toplevel(self)
        dlg.title("동의어 등록")
        dlg.geometry("520x220")
        ttk.Label(dlg, text="미매칭 줄").pack(anchor="w", padx=10, pady=(10,2))
        txt = tk.Text(dlg, height=3)
        txt.insert("1.0", unmatched_line)
        txt.configure(state="disabled")
        txt.pack(fill=tk.X, padx=10)

        ttk.Label(dlg, text="이 줄은 어떤 품목인가요? (상품명 선택)").pack(anchor="w", padx=10, pady=(8,2))
        combo = ttk.Combobox(dlg, values=self.catalog.all_display_names(), state="readonly")
        combo.pack(fill=tk.X, padx=10)

        ttk.Label(dlg, text="이 줄에서 품목으로 쓸 동의어/키워드").pack(anchor="w", padx=10, pady=(8,2))
        ent_syn = ttk.Entry(dlg)
        ent_syn.pack(fill=tk.X, padx=10)

        btns = ttk.Frame(dlg); btns.pack(fill=tk.X, pady=12)
        def save_and_close():
            name = combo.get()
            syn = ent_syn.get().strip()
            if not name or not syn:
                messagebox.showwarning("안내", "품목과 동의어를 모두 입력하세요.")
                return
            pid = self.catalog.find_pid_by_display_name(name)
            self.catalog.add_synonym(pid, syn)
            messagebox.showinfo("완료", f"동의어 '{syn}' → '{name}' 등록됨.\n(원할 때 상단의 '동의어 CSV에 반영'으로 저장)")
            dlg.destroy()

        ttk.Button(btns, text="저장", command=save_and_close).pack(side=tk.RIGHT, padx=6)
        ttk.Button(btns, text="취소", command=dlg.destroy).pack(side=tk.RIGHT)

    def save_synonyms(self):
        if not self.catalog.path:
            messagebox.showwarning("안내", "먼저 상품 CSV를 로딩하세요.")
            return
        ok = self.catalog.save_csv_with_synonyms()
        if ok:
            messagebox.showinfo("완료", "CSV에 동의어가 반영되었습니다.")
        else:
            messagebox.showerror("에러", "CSV 저장 중 문제가 발생했습니다.")

if __name__ == "__main__":
    App().mainloop()
