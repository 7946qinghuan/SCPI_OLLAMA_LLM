import re
import os
import pymupdf
import numpy as np
import unicodedata


class PDFAnalyzer(object):
    def __init__(self, input_path, output_path):
        """
        初始化PDF目录分析器

        :param input_path: 输入PDF文件路径
        :param output_path: 输出目录路径
        """
        self.input_path = input_path
        self.output_path = output_path
        if os.path.exists(self.input_path):
            self.basename = os.path.basename(self.input_path).split('.')[0]
        else:
            print(f"PDF path:{self.input_path} is not exist.")
            return

    def get_text_from_page(self, start_page, end_page):
        doc = pymupdf.open(self.input_path)
        page_list = list(range(start_page - 1, end_page))
        doc.select(page_list)
        text_all = ""
        for page in doc:
            text = page.get_text()
            text_all += text

        return text_all

    def find_toc_start(self):
        """
        查找PDF中目录的起始页

        :return: (文件名, 起始页码, 匹配的目录标记文本) 或 None
        """
        # 定义可能的目录标记文本，支持中英文
        marker_terms = ["目录", "Contents", "Table of Contents"]

        # 生成目录标记的正则表达式模式，允许标记词中有任意空格
        marker_patterns = []
        for term in marker_terms:
            pattern = r'\s*'.join(list(term))  # 例如："目录" → "目\s*录"
            pattern = fr'\b{pattern}\b'  # 添加单词边界
            marker_patterns.append((term, re.compile(pattern, re.IGNORECASE)))

        doc = pymupdf.open(self.input_path)
        # 遍历所有页面寻找目录标记
        for page_num in range(len(doc)):
            page = doc[page_num]
            current_text = page.get_text().lower()
            for term, pattern in marker_patterns:
                match = pattern.search(current_text)
                if match:
                    print(f"在第 {page_num + 1} 页找到目录标记: {term}")
                    print(f"匹配文本: {match.group()}")
                    doc.close()
                    return self.basename, page_num, match.group()
        print("未找到目录标记")
        doc.close()
        return None

    def find_toc_end(self, basename, start_page, start_text):
        """
        根据目录起始页查找目录结束页

        :param basename: 文件名
        :param start_page: 目录起始页码
        :param start_text: 目录标记文本
        :return: 目录结束页码或None
        """
        doc = pymupdf.open(self.input_path)
        page = doc[start_page]
        links = page.get_links()
        link_goto = []

        # 筛选出内部跳转链接(LINK_GOTO或LINK_NAMED类型)
        for link in links:
            if link.get("kind") in [pymupdf.LINK_GOTO, pymupdf.LINK_NAMED]:
                link_goto.append(link)
        doc.close()

        # 假设第一个内部链接指向目录后的第一页，从而推断目录结束页
        if link_goto:
            first_link_goto = link_goto[0]
            if first_link_goto["page"] > start_page:
                end_page = link_goto[0]["page"] - 1
                print(f"pdf_name:{basename}:\n"
                      f" -start_page: {start_page + 1}, \n"
                      f" -find: {start_text}, \n"
                      f" -end_page: {end_page + 1}")
                return end_page
        print(f"pdf_name:{basename}:\n"
              f" -start_page: {start_page}, \n"
              f" -find: {start_text}, \n"
              f" -end_page: None")
        return None

    def collect_toc_structure(self, start_page, end_page):
        """
        收集目录结构并分配层级

        :param start_page: 目录起始页码
        :param end_page: 目录结束页码
        :return: 处理后的目录结构列表，每个元素为[层级, 标题, 目标页码, None]
        """
        doc = pymupdf.open(self.input_path)
        toc_pages = list(range(start_page, end_page + 1))
        all_menu = []

        # 遍历目录页提取链接文本
        for page_num in toc_pages:
            page = doc[page_num]
            links = page.get_links()
            for link in links:
                if link.get("kind") in [pymupdf.LINK_GOTO, pymupdf.LINK_NAMED]:
                    target_page = link.get("page")
                    link_rect = link.get("from")
                    if not link_rect:
                        continue

                    # 扩展链接区域以获取完整标题文本
                    expanded_rect = pymupdf.Rect(
                        np.floor(link_rect[0]),
                        np.floor(link_rect[1]),
                        np.ceil(link_rect[2]),
                        np.ceil(link_rect[3])
                    )

                    # 提取链接区域内的文本并处理
                    link_text = page.get_text("text", clip=expanded_rect).strip()
                    processed_text = re.sub(r'\.\.\s*.*', '', link_text)  # 移除页码前的省略号
                    all_menu.append([None, processed_text, target_page + 1, None])

        result = []
        prev_level = 1  # 记录上一个处理的目录项层级
        prev_num_level = 1  # 记录上一个有数字编号的目录项层级
        appendix_keywords = ['附 录']  # 附录相关关键词

        # 分析目录项并分配层级
        for item in all_menu:
            title = item[1].strip()
            page = item[2]

            # 处理附录标题，设为一级标题并重置编号层级
            if any(keyword in title for keyword in appendix_keywords):
                level = 1
                prev_num_level = 1  # 重置编号层级，确保附录后章节正确编号
            else:
                # 匹配数字编号模式确定层级
                num_match = re.match(r'^(\d+(\.\d+)*)', title)
                if num_match:
                    # 计算小数点数量+1作为层级，如"2.1.3"层级为3
                    level = num_match.group(1).count('.') + 1
                    prev_num_level = level  # 更新编号层级
                else:
                    # 无编号项层级为上一个编号层级+1，但不超过父级层级+1
                    level = min(prev_num_level + 1, prev_level + 1)

            level = max(1, level)  # 确保层级至少为1
            prev_level = level  # 更新当前层级
            result.append([level, title, page, None])

        doc.close()
        return result

    def get_all_menu(self, simple=True):
        """
        获取并处理目录信息，计算每个目录项的结束页

        :param simple: 是否使用简单模式(直接调用PyMuPDF的get_toc)
        :return: 处理后的目录信息列表，每个元素为字典包含层级、标题、起始页和结束页
        """
        doc = pymupdf.open(self.input_path)
        page_count = doc.page_count
        all_menu = doc.get_toc(simple=simple)  # 尝试使用PyMuPDF内置方法获取目录

        # 如果PyMuPDF无法获取目录，使用自定义方法提取
        if not all_menu:
            basename, start_page, start_text = self.find_toc_start()
            end_page = self.find_toc_end(basename, start_page, start_text)
            all_menu = self.collect_toc_structure(start_page, end_page)

        all_menu_change = []
        # 计算每个目录项的结束页
        for i in range(len(all_menu)):
            level = all_menu[i][0]
            text = all_menu[i][1]
            start_page = all_menu[i][2]
            end_page = None

            # 寻找当前目录项的结束页：下一个同级或更高级目录项的起始页-1
            for j in range(i + 1, len(all_menu)):
                next_level = all_menu[j][0]
                next_start_page = all_menu[j][2]
                if next_level <= level:
                    end_page = next_start_page - 1
                    break

            # 如果没有找到结束页，设为文档最后一页
            if end_page is None:
                end_page = page_count

            all_menu_change.append({
                "level": level,
                "text": text,
                "start_page": start_page,
                "end_page": end_page
            })

        doc.close()
        return all_menu_change

    # 辅助函数：计算字符串在屏幕上占用的显示宽度
    def get_display_width(self, text):
        width = 0
        for char in text:
            # 判断字符的Unicode属性，'East Asian Width' (EA)
            # 'F' (Fullwidth), 'W' (Wide) 视为双倍宽度
            # 'H' (Halfwidth), 'Na' (Narrow), 'N' (Neutral), 'A' (Ambiguous) 视为单倍宽度
            # 对于中文，通常属于 'F' 或 'W'
            if unicodedata.east_asian_width(char) in ('F', 'W'):
                width += 2
            else:
                width += 1
        return width

    def save_menu_to_txt(self, all_menu):
        """保存目录到文本文件，修复格式化错误"""
        output_path = os.path.join(self.output_path, 'menu.txt')

        # 计算最大宽度时，使用新的get_display_width函数
        max_level_width = self.get_display_width("Level")
        max_text_width = self.get_display_width("Text")
        max_start_width = self.get_display_width("Start")
        max_end_width = self.get_display_width("End")

        for item in all_menu:
            max_level_width = max(max_level_width, self.get_display_width(str(item['level'])))
            max_text_width = max(max_text_width, self.get_display_width(item['text']))
            max_start_width = max(max_start_width, self.get_display_width(str(item['start_page'])))
            max_end_width = max(max_end_width, self.get_display_width(str(item['end_page'])))

        with open(output_path, 'w', encoding='utf-8') as f:
            # 写入标题行，仍然使用max_width进行格式化
            header_line = (
                f"{'Level':<{max_level_width}} | "
                f"{'Text':<{max_text_width}} | "
                f"{'Start':<{max_start_width}} | "
                f"{'End':<{max_end_width}}"
            )
            f.write(header_line + "\n")
            f.write("-" * self.get_display_width(header_line) + "\n") # 分隔线长度也用显示宽度计算

            for item in all_menu:
                level = str(item['level']) # 转换为字符串
                title = item['text']
                start = str(item['start_page']) # 转换为字符串
                end = str(item['end_page'])     # 转换为字符串

                # 构建行时，需要手动计算填充空格的数量
                # 例如：f"{content}{' ' * (max_width - current_display_width)}"
                line = (
                    f"{level}{' ' * (max_level_width - self.get_display_width(level))} | "
                    f"{title}{' ' * (max_text_width - self.get_display_width(title))} | "
                    f"{start}{' ' * (max_start_width - self.get_display_width(start))} | "
                    f"{end}{' ' * (max_end_width - self.get_display_width(end))}"
                )
                f.write(line + "\n")

        print(f"目录已保存至: {output_path}")

    def save_requirement_page_to_txt(self, start_page, end_page):
        doc = pymupdf.open(self.input_path)  # 打开文档
        output_pdf = os.path.join(self.output_path, f"{self.basename}_{start_page}_{end_page}.pdf")
        page_list = list(range(start_page - 1, end_page))
        doc.select(page_list)
        doc.save(output_pdf)  # 保存文档
        doc.close()

    def save_pages_as_images(self, page_numbers: list, img_format: str = "png", dpi: int = 300):
        """
        保存用户指定的页数列表为图片。

        :param page_numbers: 需要保存为图片的页码列表 (1-based)。
                                例如：[1, 3, 5, 8, 23, 67]
        :param img_format: 图片格式，例如 "png", "jpeg", "jpg"。默认为 "png"。
        :param dpi: 图片分辨率，每英寸点数。DPI越高，图片越清晰，文件越大。默认为300。
        :return: 保存的图片文件路径列表
        """
        doc = pymupdf.open(self.input_path)
        saved_image_paths = []

        if not page_numbers:
            print("未指定需要保存的页码。")
            doc.close()
            return []

        # 确保图片格式有效
        if img_format.lower() not in ["png", "jpeg", "jpg"]:
            print(f"不支持的图片格式: {img_format}。请使用 'png', 'jpeg' 或 'jpg'。")
            doc.close()
            return []

        # 创建图片输出子目录
        img_output_dir = os.path.join(self.output_path, "images")
        if not os.path.exists(img_output_dir):
            os.makedirs(img_output_dir)
            print(f"已创建图片输出目录: {img_output_dir}")

        for page_num in sorted(list(set(page_numbers))):  # 对页码去重并排序，避免重复处理
            # 检查页码是否在有效范围内 (1-based)
            if 1 <= page_num <= doc.page_count:
                page_index = page_num - 1  # 转换为0-based索引
                page = doc[page_index]

                # 设置渲染参数 (dpi)
                zoom_x = dpi / 72.0
                zoom_y = dpi / 72.0
                mat = pymupdf.Matrix(zoom_x, zoom_y)

                # 渲染页面为pixmap
                pix = page.get_pixmap(matrix=mat)

                # 构建图片文件名和路径
                img_filename = f"{self.basename}_page_{page_num}.{img_format.lower()}"
                img_path = os.path.join(img_output_dir, img_filename)

                # 保存pixmap为图片文件
                pix.save(img_path)
                saved_image_paths.append(img_path)
                print(f"页面 {page_num} 已保存为图片: {img_path}")
            else:
                print(f"警告: 页码 {page_num} 超出PDF文档范围 (总页数: {doc.page_count})，已跳过。")

        doc.close()
        return saved_image_paths


if __name__ == '__main__':
    pdf_list = [
        r"D:\liuzhihao\MyProject\LLM\example\input\Ceyear\1466系列信号发生器程控手册.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Ceyear\3674、3672、3671、3650、3657系列矢量网络分析仪编程手册.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Ceyear\4082_4052系列信号频谱分析仪程控手册.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Keysight\9018-18183.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Keysight\AC680XB-Series-Operating-and-Programming-Guide.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Keysight\AC6800B Series Basic AC Sources.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Keysight\AC6900-Series-Operating-and-Programming-Guide.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Keysight\Keysight E8257D program guide.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Keysight\Keysight N1911A Power Meters Programming Guide.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Keysight\Keysight X-Series Signal user manual.pdf",
        r"D:\liuzhihao\MyProject\LLM\example\input\Keysight\Keysight 2000X-series Osc.pdf",
    ]
    input_pdf_path = pdf_list[0]
    base_output_dir = r"D:\liuzhihao\MyProject\SCPI_LLM\output"
    output_pdf_path = base_output_dir

    pdf_analyzer = PDFAnalyzer(input_pdf_path, output_pdf_path)
    analyzed_menu = pdf_analyzer.get_all_menu()
    text = pdf_analyzer.get_text_from_page(1, 2)
    print(text)
    # pdf_analyzer.save_menu_to_txt(analyzed_menu)
    # print(f"分析文件: {os.path.basename(input_pdf_path)}\n")
    # 打印完整目录结构
    # for item in analyzed_menu:
    #     indent = "\t" * (item["level"] - 1)
    #     print(f"{indent}level: {item['level']}\t text: \"{item['text']}\"\t start_page: {item['start_page']}\t end_page: {item['end_page']}")