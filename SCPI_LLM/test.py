import json
import re
import os
import sys
import argparse # 导入 argparse 模块
from pathlib import Path
from typing import List

# 获取项目根目录（假设SCPI_LLM_V2是根目录）
project_root = str(Path(__file__).resolve().parent.parent)
sys.path.append(project_root)
# from ollama import chat # 已移除直接导入，转为使用自定义客户端

from SCPI_LLM.utils import read_full_text
from SCPI_LLM.utils import extract_and_sort_images
from SCPI_LLM.pdfanalyzer import PDFAnalyzer
from SCPI_LLM.myollama import OllamaGenerateClient, OllamaChatClient

# work_path = os.getcwd() # 此行在使用了 Path(__file__).resolve().parent.parent 后可能不再需要，但保留以防万一

def setup_init(input_pdf_path, output_dir):
    """初始化 PDF 分析器和 Ollama 客户端"""
    pdf_analyzer = PDFAnalyzer(input_pdf_path, output_dir)
    ollama_generate = OllamaGenerateClient()
    ollama_chat = OllamaChatClient()
    return pdf_analyzer, ollama_generate, ollama_chat


def get_basic_info(pdf_analyzer, ollama, model="deepseek-r1:8b"):
    """
    从 PDF 的首页内容中提取基本信息（制造商、仪器、型号）。
    通过 Ollama 模型进行结构化信息提取。
    """
    ollama.set_model(model)
    homepage = pdf_analyzer.get_text_from_page(1, 2)
    # 确保 prompt_path 基于项目根目录或当前脚本目录
    prompt_path = os.path.join(Path(__file__).resolve().parent, "config", "prompts", "Extraction_of_basic_information.txt")
    question = read_full_text(prompt_path)
    prompt = homepage + question

    output_info = ollama.generate(prompt, is_print=True, stream=True, temperature=0.3, show_metrics=True)

    pattern = r'```json\s*([\s\S]*?)\s*```'
    all_json_matches = re.findall(pattern, output_info, re.DOTALL)

    if all_json_matches:
        json_str = all_json_matches[-1]
        try:
            data = json.loads(json_str)
            manufacturer = data.get('manufacturer', [])
            instrument = data.get('instrument', [])
            model = data.get('model', [])
            print("制造商:", manufacturer)
            print("仪器类型:", instrument)
            print("型号:", model)
            return {
                'manufacturer': manufacturer,
                'instrument': instrument,
                'model': model
            }
        except json.JSONDecodeError as e:
            print(f"JSON解析错误: {e}")
            return None
    else:
        print("未找到JSON代码块")
        return None


def get_relevant_scpi_menu_pages(basic_info, pdf_analyzer):
    """
    根据提取到的基本信息（特别是制造商），识别相关制造商的SCPI命令关键词，
    并过滤PDF目录以获取包含这些关键词的页面范围。
    """
    # 确保 menu_dir 基于项目根目录或当前脚本目录
    menu_dir = os.path.join(Path(__file__).resolve().parent, "config", "menu_info")
    manufacturer_list_path = os.path.join(menu_dir, "manufacturer_list.json")

    # --- 1. 读取制造商关键词列表 ---
    try:
        with open(manufacturer_list_path, "r", encoding="utf-8") as f:
            manufacturer_mapping = json.load(f)["manufacturer"]
    except FileNotFoundError:
        print(f"错误: 制造商关键词文件未找到: {manufacturer_list_path}")
        return None
    except json.JSONDecodeError:
        print(f"错误: 制造商关键词文件 {manufacturer_list_path} 解析失败。")
        return None

    # --- 2. 识别 PDF 的制造商 ---
    pattern_dict = {}
    for manuf_name, keywords in manufacturer_mapping.items():
        pattern = re.compile("|".join(keywords), re.IGNORECASE)
        pattern_dict[manuf_name] = pattern

    manufacturers_from_basic_info = basic_info.get('manufacturer', [])
    manufacturer_text_to_match = ''
    if manufacturers_from_basic_info:
        manufacturer_text_to_match = str(manufacturers_from_basic_info[0])

    matched_manufacturer_name = None
    if manufacturer_text_to_match:
        for manuf_name, pattern in pattern_dict.items():
            if pattern.search(manufacturer_text_to_match):
                matched_manufacturer_name = manuf_name
                break

    if not matched_manufacturer_name:
        print(f"未匹配到已知制造商，待匹配文本: '{manufacturer_text_to_match}'")
        return None

    print(f"匹配到制造商: {matched_manufacturer_name}")

    # --- 3. 根据识别到的制造商加载其特定 SCPI 命令关键词 ---
    manufacturer_specific_menu_path = os.path.join(menu_dir, f"{matched_manufacturer_name}.json")
    try:
        with open(manufacturer_specific_menu_path, "r", encoding="utf-8") as f:
            scpi_menu_data = json.load(f)["scpi_menu"]
    except FileNotFoundError:
        print(f"错误: 制造商特定 SCPI 命令文件未找到: {manufacturer_specific_menu_path}")
        return None
    except json.JSONDecodeError:
        print(f"错误: 制造商特定 SCPI 命令文件 {manufacturer_specific_menu_path} 解析失败。")
        return None

    command_keywords = []
    if "general_command" in scpi_menu_data and isinstance(scpi_menu_data["general_command"], list):
        command_keywords.extend(scpi_menu_data["general_command"])
    if "subsystem_command" in scpi_menu_data and isinstance(scpi_menu_data["subsystem_command"], list):
        command_keywords.extend(scpi_menu_data["subsystem_command"])

    if not command_keywords:
        print(f"警告: 制造商 '{matched_manufacturer_name}' 没有配置 SCPI 命令关键词。")
        return None

    # --- 4. 获取 PDF 的所有目录 ---
    all_menu = pdf_analyzer.get_all_menu()

    # --- 5. 根据 SCPI 命令关键词过滤相关目录 ---
    filter_pattern = re.compile("|".join(command_keywords), re.IGNORECASE)

    matched_menus = []
    for menu_item in all_menu:
        text = menu_item['text']
        if filter_pattern.search(text):
            matched_menus.append(menu_item)

    if not matched_menus:
        print("未找到包含 SCPI 命令关键词的目录项。")
        return None

    # --- 6. 整合匹配到的目录页码 ---
    menu_pages_for_scpi = []
    print("\n可能出现SCPI命令的目录:")
    for menu in matched_menus:
        menu_pages_for_scpi.extend(list(range(menu["start_page"], menu["end_page"]+1)))
        print(
            f"  层级: {menu['level']}\t 文本: \"{menu['text']}\"\t 起始页: {menu['start_page']}\t 结束页: {menu['end_page']}"
        )

    menu_pages_for_scpi = sorted(list(set(menu_pages_for_scpi)))
    print(f"\n匹配到的SCPI命令相关页码 (基于1索引): {menu_pages_for_scpi}")

    return menu_pages_for_scpi

# 封装 JSON 解析和处理逻辑
def parse_and_process_scpi_json(
        scpi_full_response_content: str,
        img_path: str
) -> List[dict]:
    """
    解析模型返回的SCPI JSON字符串，并处理可能的错误。
    优先提取被 ```json ``` 包裹的内容。
    始终返回一个 JSON 对象的列表，即使只解析出一个命令。

    Args:
        scpi_full_response_content: 模型返回的包含JSON的完整文本内容。
        img_path: 当前处理的图片路径，用于错误日志。

    Returns:
        解析后的JSON字典列表，如果解析失败则返回包含错误信息的列表。
    """
    try:
        json_string_to_parse = ""
        json_match = re.search(r'```json\s*([\s\S]*?)\s*```', scpi_full_response_content, re.DOTALL)

        if json_match:
            json_string_to_parse = json_match.group(1).strip()
            print(f"检测到 JSON 代码块并提取内容。")
        else:
            start_index = -1
            end_index = -1

            for char_idx, char in enumerate(scpi_full_response_content):
                if char == '{' or char == '[':
                    start_index = char_idx
                    break

            for char_idx in range(len(scpi_full_response_content) - 1, -1, -1):
                char = scpi_full_response_content[char_idx]
                if char == '}' or char == ']':
                    end_index = char_idx
                    break

            if start_index != -1 and end_index != -1 and end_index > start_index:
                json_string_to_parse = scpi_full_response_content[start_index: end_index + 1].strip()
                print(f"未检测到 JSON 代码块，尝试从原始响应中提取 JSON 片段。")
            else:
                print(
                    f"警告：无法从 SCPI 提取结果中找到任何有效的 JSON 起始或结束字符，图片: {os.path.basename(img_path)}")
                return [{
                    "error": "No valid JSON structure found in response",
                    "raw_output": scpi_full_response_content,
                    "image": os.path.basename(img_path)
                }]

        if not json_string_to_parse:
            print(f"警告：提取到的 JSON 字符串为空，图片: {os.path.basename(img_path)}")
            return [{
                "error": "Extracted JSON string is empty",
                "raw_output": scpi_full_response_content,
                "image": os.path.basename(img_path)
            }]

        parsed_data = json.loads(json_string_to_parse)

        if isinstance(parsed_data, dict):
            final_result = [parsed_data]
        elif isinstance(parsed_data, list):
            final_result = parsed_data
        else:
            print(
                f"警告：SCPI 提取结果解析为非字典/列表类型 ({type(parsed_data).__name__})，图片: {os.path.basename(img_path)}")
            return [{
                "error": f"Unexpected JSON format: {type(parsed_data).__name__}",
                "raw_output": scpi_full_response_content,
                "image": os.path.basename(img_path)
            }]

        print(f"SCPI 提取结果 (解析成功):\n{json.dumps(final_result, indent=4, ensure_ascii=False)}\n")
        return final_result

    except json.JSONDecodeError as json_e:
        print(f"警告：解析 SCPI 提取结果 JSON 时发生错误，图片: {os.path.basename(img_path)}，错误: {json_e}")
        return [{
            "error": str(json_e),
            "raw_output": scpi_full_response_content,
            "image": os.path.basename(img_path)
        }]
    except Exception as parse_e:
        print(f"警告：处理 SCPI 提取结果时发生未知错误，图片: {os.path.basename(img_path)}，错误: {parse_e}")
        return [{
            "error": str(parse_e),
            "raw_output": scpi_full_response_content,
            "image": os.path.basename(img_path)
        }]


def process_image_for_scpi_commands(
    ollama_chat_client: OllamaChatClient,
    img_path: str,
    ollama_vision_model: str,
    ollama_text_model: str,
    base_image_to_markdown_prompt: str,
    scpi_extraction_prompt: str,
    is_print: bool = True,
    show_metrics: bool = True,
    detect_repeat: bool = True
) -> tuple[str, List[dict]]:
    """
    处理单张图片：首先将图片内容转换为Markdown，然后从Markdown中提取 SCPI 命令。
    """
    current_markdown_output = ""
    current_scpi_json_output = []

    print(f"\n--- 正在分析图片: {os.path.basename(img_path)} (使用 {ollama_vision_model}) ---")

    ollama_chat_client.set_model(ollama_vision_model)
    image_analysis_messages = [
        {"role": "user", "content": base_image_to_markdown_prompt, "images": [img_path]}
    ]

    image_analysis_result = ollama_chat_client.chat(
        messages=image_analysis_messages,
        stream=True,
        temperature=0,
        num_predict=4096,
        is_print=is_print,
        show_metrics=show_metrics,
        detect_repeat=detect_repeat
    )

    if not image_analysis_result or "错误：" in image_analysis_result:
        print(f"跳过图片 '{os.path.basename(img_path)}' 的 SCPI 提取，因为图片分析失败或为空。")
        current_markdown_output = f"图片分析失败或无内容：{image_analysis_result}"
        current_scpi_json_output = [{
            "error": "Image analysis failed or returned empty content",
            "raw_output": image_analysis_result,
            "image": os.path.basename(img_path)
        }]
        return current_markdown_output, current_scpi_json_output

    current_markdown_output = image_analysis_result

    print(f"\n--- 正在从图片 '{os.path.basename(img_path)}' 的 Markdown 描述中提取 SCPI 命令 (使用 {ollama_text_model}) ---")

    ollama_chat_client.set_model(ollama_text_model)
    user_input_for_scpi = scpi_extraction_prompt + "\n```markdown\n" + image_analysis_result + "\n```"
    scpi_extraction_messages = [
        {'role': 'user', 'content': user_input_for_scpi}
    ]

    scpi_full_response_content = ollama_chat_client.chat(
        messages=scpi_extraction_messages,
        stream=True,
        temperature=0.2,
        num_predict=4096,
        is_print=is_print,
        show_metrics=show_metrics,
        detect_repeat=detect_repeat
    )

    current_scpi_json_output = parse_and_process_scpi_json(scpi_full_response_content, img_path)

    return current_markdown_output, current_scpi_json_output


def main():
    # --- 1. 设置命令行参数解析 ---
    parser = argparse.ArgumentParser(description="从PDF文档中提取SCPI命令并输出为JSON格式。")
    parser.add_argument(
        '-i', '--input_pdf',
        type=str,
        required=True,
        help='输入PDF文件的完整路径。例如: D:\\docs\\manual.pdf'
    )
    parser.add_argument(
        '-o', '--output_dir',
        type=str,
        default=os.path.join(os.getcwd(), "output"), # 默认输出到当前工作目录下的 'output' 文件夹
        help='输出JSON文件和图片文件的目录。如果不存在将自动创建。例如: D:\\results'
    )
    parser.add_argument(
        '-v', '--vision_model',
        type=str,
        default='qwen2.5vl:7b', # 默认视觉模型
        help='用于图片转Markdown的Ollama视觉模型名称。例如: qwen2.5vl:7b'
    )
    parser.add_argument(
        '-t', '--text_model',
        type=str,
        default='qwen2.5:7b', # 默认文本模型
        help='用于Markdown转JSON的Ollama文本模型名称。例如: deepseek-r1:8b'
    )

    args = parser.parse_args()

    input_pdf_path = args.input_pdf
    output_dir = args.output_dir
    ollama_vision_model = args.vision_model
    ollama_text_model = args.text_model

    # 确保输出目录存在
    Path(output_dir).mkdir(parents=True, exist_ok=True)
    target_image_directory = os.path.join(output_dir, "images")
    Path(target_image_directory).mkdir(parents=True, exist_ok=True)


    print(f"输入PDF路径: {input_pdf_path}")
    print(f"输出目录: {output_dir}")
    print(f"视觉模型: {ollama_vision_model}")
    print(f"文本模型: {ollama_text_model}")

    pdf_analyzer, ollama_generate, ollama_chat = setup_init(input_pdf_path, output_dir)

    # 步骤 1: 提取基本信息
    print("\n--- 正在提取PDF基本信息 ---")
    basic_info = get_basic_info(pdf_analyzer, ollama_generate, model="deepseek-r1:8b") # 使用 deepseek-r1:8b 提取基本信息

    if basic_info:
        # 步骤 2: 获取相关SCPI菜单页码并保存为图片
        print("\n--- 正在识别相关SCPI菜单页码并保存图片 ---")
        relevant_pages = get_relevant_scpi_menu_pages(basic_info, pdf_analyzer)
        if relevant_pages:
            print(f"将相关页码保存为图片到: {target_image_directory}")
            pdf_analyzer.save_pages_as_images(relevant_pages, dpi=144)
        else:
            print("未找到与SCPI命令相关的页面，跳过图片提取。")
            return # 如果没有相关页面，则直接退出

        # 步骤 3: 设置模型和提示词
        base_image_to_markdown_prompt = '请你将这张图片中的内容描述出来并转换为 Markdown 格式。'

        EXPECTED_COMMAND_JSON_FORMAT = """
                {
                    "command": "命令名称，例如 *ESR?",
                    "is_query": "True/False",
                    "description": "命令的详细描述",
                    "set_format": "设置命令的格式（如果有）",
                    "query_format": "查询命令的格式（如果有）",
                    "return_value": "查询命令的返回值描述",
                    "parameter_description": "参数的详细描述",
                    "example": "命令的使用示例",
                    "explanation": "命令的进一步解释或注意事项",
                    "reset_state": "命令执行后的复位状态描述",
                    "key_path": "与命令相关的按键路径或操作步骤",
                    "chart_title": "如果命令关联图表，这是图表的标题",
                    "chart_markdown": "如果命令关联图表，这是图表的 Markdown 文本形式",
                    "chart_data": [
                        {"列名1": "值1", "列名2": "值2"}
                    ]
                }
                """
        scpi_extraction_prompt = f"""
                请你将Markdown格式文本里的命令及其相关描述信息提取出来，并转换为 JSON 格式。
                请严格遵循以下 JSON 格式模板，确保所有字段的键名（key）完全一致。
                如果文本中找不到某个字段的信息，请将该字段的值（value）留空字符串 ""，空列表 []，或相应的布尔值 false。
                请确保 'command' 字段始终存在。

                JSON 格式模板：
                {EXPECTED_COMMAND_JSON_FORMAT}

                以下是待处理的 Markdown 文本：
                """
        try:
            # 4. 提取并排序图片路径
            sorted_image_paths = extract_and_sort_images(
                target_image_directory,
                sort_by="name",
                reverse=False
            )

            print(f"已找到并排序的图片路径列表 ({len(sorted_image_paths)} 张): {sorted_image_paths}")

            if not sorted_image_paths:
                print("没有找到任何图片可供分析。请检查PDF中是否存在SCPI相关内容或图片是否成功生成。")
                return
            else:
                print("\n--- 开始逐一分析图片并提取SCPI命令 ---")
                all_markdown_output = []
                all_scpi_json_output = []

                # 5. 遍历图片并调用处理函数
                for i, img_path in enumerate(sorted_image_paths[1:2]): # 遍历所有图片
                    markdown_result, json_result_list = process_image_for_scpi_commands(
                        ollama_chat,
                        img_path,
                        ollama_vision_model,
                        ollama_text_model,
                        base_image_to_markdown_prompt,
                        scpi_extraction_prompt,
                        is_print=True,
                        show_metrics=True,
                        detect_repeat=True
                    )

                    all_markdown_output.append(f"## 图片 {i + 1}: {os.path.basename(img_path)}\n\n")
                    all_markdown_output.append(markdown_result)
                    all_markdown_output.append("\n---\n\n")

                    all_scpi_json_output.extend(json_result_list)

                print("--- 所有图片分析完成 ---")

                # 6. 保存合并后的 Markdown 报告
                output_markdown_filename = os.path.join(output_dir, "combined_image_analysis_report.md")
                with open(output_markdown_filename, "w", encoding="utf-8") as f:
                    f.write("".join(all_markdown_output))
                print(f"\n完整的合并 Markdown 分析报告已保存到：{output_markdown_filename}")

                # 7. 保存提取的 SCPI JSON 数据
                output_json_filename = os.path.join(output_dir, "extracted_scpi_commands.json")
                with open(output_json_filename, "w", encoding="utf-8") as f:
                    json.dump(all_scpi_json_output, f, indent=4, ensure_ascii=False)
                print(f"所有提取的 SCPI 命令 JSON 数据已保存到：{output_json_filename}")

        except FileNotFoundError as fnfe:
            print(f"文件系统错误: {fnfe}")
        except NotADirectoryError as nde:
            print(f"文件系统错误: {nde}")
        except Exception as e:
            print(f"执行过程中发生未知错误: {e}")
    else:
        print("未成功提取PDF基本信息，程序终止。")


if __name__ == '__main__':
    main()