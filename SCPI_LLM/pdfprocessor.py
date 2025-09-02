import json
import re
import os
import shutil
import sys
from os.path import basename
from pathlib import Path
from typing import List, Union

# Assume project_root is correctly set up for your environment
# 这行用于将项目根目录添加到sys.path，以便SCPI_LLM包可以被导入
project_root = str(Path(__file__).resolve().parent.parent)
sys.path.append(project_root)

# If 'ollama' is an external library, it should be importable directly
# If it's a local module, ensure your sys.path correctly points to its location.
try:
    from ollama import chat
except ImportError:
    print("Error: The 'ollama' library is not installed or not found. Please install it (`pip install ollama`).")
    # sys.exit(1) # 在 FastAPI 应用中不应该直接 exit，而是抛出异常


# Assuming these are local utility modules within SCPI_LLM
try:
    from SCPI_LLM.utils import read_full_text, extract_and_sort_images
    from SCPI_LLM.pdfanalyzer import PDFAnalyzer
except ImportError as e:
    print(f"Error importing local modules: {e}")
    print("Please ensure your 'SCPI_LLM' package structure is correct and accessible.")
    # sys.exit(1) # 在 FastAPI 应用中不应该直接 exit，而是抛出异常


class PDFProcessor:
    """
    A class to process PDF documents, extract basic information,
    identify relevant SCPI command pages, extract images from those pages,
    and then use an Ollama vision model to extract SCPI command information
    from the extracted images.
    """

    # Define the expected JSON format for SCPI commands as a class constant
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

    def __init__(self, input_pdf_path: str, output_dir: str):
        """
        Initializes the PDFProcessor with the input PDF path and output directory.

        Args:
            input_pdf_path: The absolute path to the input PDF file.
            output_dir: The directory where extracted images and JSON/Markdown outputs will be saved.
        """
        if not Path(input_pdf_path).is_file():
            raise FileNotFoundError(f"Input PDF file not found: {input_pdf_path}")
        if not Path(output_dir).is_dir():
            Path(output_dir).mkdir(parents=True, exist_ok=True) # Create output directory if it doesn't exist

        self.input_pdf_path = input_pdf_path
        self.output_dir = output_dir
        self.images_output_dir = os.path.join(output_dir, "images")
        Path(self.images_output_dir).mkdir(parents=True, exist_ok=True) # Ensure images directory exists

        self.pdf_analyzer = PDFAnalyzer(self.input_pdf_path, self.output_dir)
        # Ollama clients are now handled directly via ollama.chat and model specification
        # self.ollama_generate = OllamaGenerateClient() # Not directly used in the refactored code
        # self.ollama_chat = OllamaChatClient() # Not directly used in the refactored code
        # self.work_path = os.getcwd() # Or define based on project structure if needed
        # 移除 self.work_path = os.getcwd()
        # 直接使用 Path(__file__).resolve().parent 来获取当前文件（pdfprocessor.py）所在的目录
        # 也就是 D:\liuzhihao\MyProject\SCPI_LLM_V3\SCPI_LLM
        self.base_module_path = Path(__file__).resolve().parent  # <--- 关键修改点
        print(f"PDFProcessor initialized. Base module path: {self.base_module_path}")  # 调试信息



    def get_basic_info(self, model: str = "deepseek-r1:8b") -> Union[dict, None]:
        """
        Extracts basic information (manufacturer, instrument, model) from the PDF's
        first few pages using an Ollama language model.

        Args:
            model: The Ollama model to use for basic information extraction.

        Returns:
            A dictionary containing 'manufacturer', 'instrument', and 'model' lists,
            or None if extraction fails.
        """
        print(f"\n--- Extracting basic information using model: {model} ---")
        homepage = self.pdf_analyzer.get_text_from_page(1, 2)
        prompt_path = self.base_module_path / "config" / "prompts" / "Extraction_of_basic_information.txt" # <--- 关键修改点
        prompt_path = str(prompt_path)  # 转换为字符串，因为 os.path.join 可能更习惯字符串

        try:
            question = read_full_text(prompt_path)
            # 在这里添加一个检查，如果 read_full_text 返回None（读取失败），立即处理
            if question is None:
                print(f"Error: Failed to read content from prompt file {prompt_path}")
                return None  # 或者抛出更具体的异常
        except FileNotFoundError:
            print(f"Error: Prompt file not found at {prompt_path}")
            return None
        except Exception as e:  # 捕获 read_full_text 可能抛出的其他异常
            print(f"Error reading prompt file {prompt_path}: {e}")
            return None

        # 确保 homepage 不是 None，如果 get_text_from_page 失败了
        if homepage is None:
            print("Error: Could not extract text from PDF homepage for basic info.")
            return None
        prompt = homepage + question

        # Use ollama.chat directly for generating responses
        try:
            response_stream = chat(
                model=model,
                messages=[{'role': 'user', 'content': prompt}],
                stream=True,
                options={'temperature': 0.3, 'num_predict': 4096}
            )

            output_info = ""
            for chunk in response_stream:
                if chunk.get('message', {}).get('content'):
                    output_info += chunk['message']['content']
                    # print(chunk['message']['content'], end="", flush=True) # For real-time printing

            pattern = r'```json\s*([\s\S]*?)\s*```'
            all_json_matches = re.findall(pattern, output_info, re.DOTALL)

            if all_json_matches:
                json_str = all_json_matches[-1]  # Get the last matched JSON block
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
                    print(f"JSON parsing error for basic info: {e}")
                    print(f"Faulty JSON string: {json_str[:500]}...") # Print first 500 chars for debug
                    return None
            else:
                print("No JSON block found for basic info.")
                print(f"Model raw output: {output_info[:500]}...")
                return None
        except Exception as e:
            print(f"Error during basic info extraction with Ollama: {e}")
            return None

    def get_relevant_scpi_menu_pages(self, basic_info: dict) -> Union[List[int], None]:
        """
        Identifies relevant SCPI command pages from the PDF's table of contents
        based on the extracted manufacturer and predefined SCPI keywords.

        Args:
            basic_info: A dictionary containing manufacturer information.

        Returns:
            A sorted list of page numbers (1-indexed) relevant to SCPI commands,
            or None if no relevant pages are found or an error occurs.
        """
        if not basic_info or not basic_info.get('manufacturer'):
            print("No basic information or manufacturer found to identify SCPI menu pages.")
            return None

        # 将 self.work_path 替换为 self.base_module_path
        menu_dir = self.base_module_path / "config" / "menu_info"  # <--- 关键修改点
        manufacturer_list_path = str(menu_dir / "manufacturer_list.json")  # <--- 关键修改点

        # --- 1. Read manufacturer keywords list ---
        try:
            with open(manufacturer_list_path, "r", encoding="utf-8") as f:
                manufacturer_mapping = json.load(f)["manufacturer"]
        except FileNotFoundError:
            print(f"Error: Manufacturer keyword file not found: {manufacturer_list_path}")
            return None
        except json.JSONDecodeError:
            print(f"Error: Manufacturer keyword file {manufacturer_list_path} parsing failed.")
            return None

        # --- 2. Identify PDF's manufacturer ---
        pattern_dict = {
            manuf_name: re.compile("|".join(keywords), re.IGNORECASE)
            for manuf_name, keywords in manufacturer_mapping.items()
        }

        manufacturers_from_basic_info = basic_info.get('manufacturer', [])
        manufacturer_text_to_match = str(manufacturers_from_basic_info[0]) if manufacturers_from_basic_info else ''

        matched_manufacturer_name = None
        if manufacturer_text_to_match:
            for manuf_name, pattern in pattern_dict.items():
                if pattern.search(manufacturer_text_to_match):
                    matched_manufacturer_name = manuf_name
                    break

        if not matched_manufacturer_name:
            print(f"No known manufacturer matched for text: '{manufacturer_text_to_match}'")
            return None

        print(f"Matched manufacturer: {matched_manufacturer_name}")

        # --- 3. Load manufacturer-specific SCPI command keywords ---
        # 将 self.work_path 替换为 self.base_module_path
        manufacturer_specific_menu_path = str(menu_dir / f"{matched_manufacturer_name}.json")  # <--- 关键修改点
        try:
            with open(manufacturer_specific_menu_path, "r", encoding="utf-8") as f:
                scpi_menu_data = json.load(f)["scpi_menu"]
        except FileNotFoundError:
            print(f"Error: Manufacturer-specific SCPI command file not found: {manufacturer_specific_menu_path}")
            return None
        except json.JSONDecodeError:
            print(f"Error: Manufacturer-specific SCPI command file {manufacturer_specific_menu_path} parsing failed.")
            return None

        command_keywords = []
        if "general_command" in scpi_menu_data and isinstance(scpi_menu_data["general_command"], list):
            command_keywords.extend(scpi_menu_data["general_command"])
        if "subsystem_command" in scpi_menu_data and isinstance(scpi_menu_data["subsystem_command"], list):
            command_keywords.extend(scpi_menu_data["subsystem_command"])

        if not command_keywords:
            print(f"Warning: Manufacturer '{matched_manufacturer_name}' has no SCPI command keywords configured.")
            return None

        # --- 4. Get all PDF table of contents entries ---
        all_menu = self.pdf_analyzer.get_all_menu()

        # --- 5. Filter relevant directory entries based on SCPI command keywords ---
        filter_pattern = re.compile("|".join(command_keywords), re.IGNORECASE)

        matched_menus = []
        for menu_item in all_menu:
            text = menu_item['text']
            if filter_pattern.search(text):
                matched_menus.append(menu_item)

        if not matched_menus:
            print("No directory entries containing SCPI command keywords found.")
            return None

        # --- 6. Aggregate matched menu page numbers ---
        menu_pages_for_scpi = []
        print("\nPossible SCPI command directories:")
        for menu in matched_menus:
            menu_pages_for_scpi.extend(list(range(menu["start_page"], menu["end_page"] + 1)))
            print(
                f"  Level: {menu['level']}\t Text: \"{menu['text']}\"\t Start Page: {menu['start_page']}\t End Page: {menu['end_page']}"
            )

        menu_pages_for_scpi = sorted(list(set(menu_pages_for_scpi)))
        print(f"\nMatched SCPI command related pages (1-indexed): {menu_pages_for_scpi}")

        return menu_pages_for_scpi

    def _analyze_single_image_with_ollama(self, image_path: str, model_name: str, base_prompt: str) -> str:
        """
        Analyzes a single image using an Ollama vision model and returns its Markdown conversion.
        This is a private helper method.

        Args:
            image_path: Absolute path to the image file.
            model_name: Ollama multi-modal model name (e.g., 'qwen2.5vl:7b').
            base_prompt: The base text prompt for the image.

        Returns:
            Markdown string of the image analysis, or an error message if an error occurs.
        """
        if not Path(image_path).is_file():
            return f"Error: Image file does not exist or is inaccessible: '{image_path}'"

        print(f"\n--- Analyzing image: {os.path.basename(image_path)} ---")
        print(f"Using model: {model_name}")
        print(f"Base prompt: '{base_prompt}'")

        try:
            response_stream = chat(
                model=model_name,
                messages=[{
                    'role': 'user',
                    'content': base_prompt,
                    'images': [image_path],
                }],
                stream=True,
                options={
                    'temperature': 0.2,
                    'num_predict': 4096
                }
            )

            image_full_response_content = ""
            print("Model response:\n")
            for chunk in response_stream:
                if chunk.get('message', {}).get('content'):
                    content_part = chunk['message']['content']
                    print(content_part, end="", flush=True)
                    image_full_response_content += content_part
            print("\n")
            return image_full_response_content

        except Exception as e:
            print(f"\nError analyzing image '{os.path.basename(image_path)}': {e}")
            return f"Error analyzing image: {e}"

    def _parse_and_process_scpi_json(self, scpi_full_response_content: str, img_path: str) -> List[dict]:
        """
        Parses the SCPI JSON string returned by the model, handling potential errors.
        Prioritizes content wrapped in ```json ```.
        Always returns a list of JSON objects, even if only one command is parsed.
        This is a private helper method.

        Args:
            scpi_full_response_content: Full text content from the model containing JSON.
            img_path: Path of the image currently being processed, for error logging.

        Returns:
            A list of parsed JSON dictionaries. If parsing fails, returns a list
            containing an error dictionary.
        """
        try:
            json_string_to_parse = ""
            json_match = re.search(r'```json\s*([\s\S]*?)\s*```', scpi_full_response_content, re.DOTALL)

            if json_match:
                json_string_to_parse = json_match.group(1).strip()
                print(f"Detected and extracted JSON code block.")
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
                    print(f"No JSON code block detected; attempting to extract JSON fragment from raw response.")
                else:
                    print(f"Warning: No valid JSON start or end characters found in SCPI extraction result for image: {os.path.basename(img_path)}")
                    return [{
                        "error": "No valid JSON structure found in response",
                        "raw_output": scpi_full_response_content,
                        "image": os.path.basename(img_path)
                    }]

            if not json_string_to_parse:
                print(f"Warning: Extracted JSON string is empty for image: {os.path.basename(img_path)}")
                return [{
                    "error": "Extracted JSON string is empty",
                    "raw_output": scpi_full_response_content,
                    "image": os.path.basename(img_path)
                }]

            parsed_data = json.loads(json_string_to_parse)

            final_result = []
            if isinstance(parsed_data, dict):
                final_result = [parsed_data]
            elif isinstance(parsed_data, list):
                final_result = parsed_data
            else:
                print(f"Warning: SCPI extraction result parsed to non-dict/list type ({type(parsed_data).__name__}) for image: {os.path.basename(img_path)}")
                return [{
                    "error": f"Unexpected JSON format: {type(parsed_data).__name__}",
                    "raw_output": scpi_full_response_content,
                    "image": os.path.basename(img_path)
                }]

            print(f"SCPI extraction result (parsed successfully):\n{json.dumps(final_result, indent=4, ensure_ascii=False)}\n")
            return final_result

        except json.JSONDecodeError as json_e:
            print(f"Warning: Error parsing SCPI JSON result for image: {os.path.basename(img_path)}, Error: {json_e}")
            return [{
                "error": str(json_e),
                "raw_output": scpi_full_response_content,
                "image": os.path.basename(img_path)
            }]
        except Exception as parse_e:
            print(f"Warning: Unknown error processing SCPI extraction result for image: {os.path.basename(img_path)}, Error: {parse_e}")
            return [{
                "error": str(parse_e),
                "raw_output": scpi_full_response_content,
                "image": os.path.basename(img_path)
            }]

    def process_pdf(self, vision_model: str = 'qwen2.5vl:7b', text_extraction_model: str = 'qwen2.5:7b', pages_to_process: Union[List[int], None] = None):
        """
        Main method to process the PDF: extract basic info, find relevant pages,
        extract images, analyze images for Markdown, and then extract SCPI commands.

        Args:
            vision_model: The Ollama vision model to use for image-to-Markdown conversion.
            text_extraction_model: The Ollama model to use for extracting SCPI JSON from Markdown.
            pages_to_process: Optional. A list of specific page numbers (1-indexed) to process.
                              If None, the system will attempt to identify relevant pages
                              based on SCPI menu keywords.
        Returns:
            Tuple[str, str]: A tuple containing the paths to the generated markdown and JSON files.
                             If an error prevents file generation, it will return empty strings or raise an exception.
                             (这里我们选择返回空字符串表示失败，或者您可以设计抛出特定异常让上层处理)
        """
        output_markdown_filename = "" # 默认值
        output_json_filename = ""   # 默认值
        all_scpi_json_output = [] # 初始化，确保即使失败也有个空列表

        try:
            basic_info = self.get_basic_info()

            relevant_pages = []
            if pages_to_process:
                relevant_pages = pages_to_process
                print(f"Processing user-specified pages: {relevant_pages}")
            elif basic_info:
                relevant_pages = self.get_relevant_scpi_menu_pages(basic_info)
                if not relevant_pages:
                    print("Could not identify relevant SCPI menu pages. Exiting.")
                    return "", "" # <--- 修改点1: 失败时返回空字符串
            else:
                print("Failed to get basic information, and no specific pages provided. Exiting.")
                return "", "" # <--- 修改点2: 失败时返回空字符串

            # 清理图片目录，防止旧图片干扰
            for f in os.listdir(self.images_output_dir):
                f_path = os.path.join(self.images_output_dir, f)
                try:
                    if os.path.isfile(f_path) or os.path.islink(f_path):
                        os.unlink(f_path)
                    elif os.path.isdir(f_path):
                        shutil.rmtree(f_path)
                except Exception as e:
                    print(f"Failed to delete {f_path}. Reason: {e}")

            print(f"Cleaned image output directory: {self.images_output_dir}")

            print(f"\n--- Saving images from relevant pages ({len(relevant_pages)} pages) ---")
            self.pdf_analyzer.save_pages_as_images(relevant_pages, dpi=144)
            print(f"Images saved to: {self.images_output_dir}")

            sorted_image_paths = extract_and_sort_images(
                self.images_output_dir,
                sort_by="name",
                reverse=False
            )

            print(f"Found and sorted image paths ({len(sorted_image_paths)} images):")

            if not sorted_image_paths:
                print("No images found to analyze after extraction.")
                return "", "" # <--- 修改点3: 失败时返回空字符串

            print("\n--- Starting image analysis and SCPI command extraction ---")
            all_markdown_output = []
            # all_scpi_json_output 已经初始化在try块顶部

            # Prompt for image to Markdown conversion
            image_to_markdown_prompt = '请你将这张图片中的内容描述出来并转换为 Markdown 格式。'

            # Prompt for SCPI JSON extraction from Markdown
            scpi_json_extraction_prompt = f"""
            请你将Markdown格式文本里的命令及其相关描述信息提取出来，并转换为 JSON 格式。
            请严格遵循以下 JSON 格式模板，确保所有字段的键名（key）完全一致。
            如果文本中找不到某个字段的信息，请将该字段的值（value）留空字符串 ""，空列表 []，或相应的布尔值 false。
            请确保 'command' 字段始终存在。

            JSON 格式模板：
            {PDFProcessor.EXPECTED_COMMAND_JSON_FORMAT}

            以下是待处理的 Markdown 文本：
            """

            for i, img_path in enumerate(sorted_image_paths[:1]):
                print(f"\nProcessing image {i + 1}/{len(sorted_image_paths)}: {os.path.basename(img_path)}")

                # Step 1: Analyze image with vision model to get Markdown description
                image_analysis_result = self._analyze_single_image_with_ollama(
                    image_path=img_path,
                    model_name=vision_model,
                    base_prompt=image_to_markdown_prompt
                )

                if "Error:" in image_analysis_result:
                    print(f"Skipping SCPI extraction for '{os.path.basename(img_path)}' due to image analysis failure.")
                    all_scpi_json_output.append({"error": image_analysis_result, "image": os.path.basename(img_path)})
                    continue

                all_markdown_output.append(f"## Image {i + 1}: {os.path.basename(img_path)}\n\n")
                all_markdown_output.append(image_analysis_result)
                all_markdown_output.append("\n---\n\n")

                # Step 2: Extract SCPI JSON from the Markdown description using a text model
                print(f"\n--- Extracting SCPI commands from Markdown description of '{os.path.basename(img_path)}' ---")
                user_input_for_scpi = scpi_json_extraction_prompt + "\n```markdown\n" + image_analysis_result + "\n```"

                try:
                    scpi_response_stream = chat(
                        model=text_extraction_model,
                        messages=[{'role': 'user', 'content': user_input_for_scpi}],
                        stream=True,
                        options={'temperature': 0.2, 'num_predict': 4096}
                    )

                    scpi_full_response_content = ""
                    print(f"Model output for SCPI extraction:\n")
                    for chunk in scpi_response_stream:
                        if chunk.get('message', {}).get('content'):
                            content_part = chunk['message']['content']
                            print(content_part, end="", flush=True)
                            scpi_full_response_content += content_part
                    print("\n")

                    parsed_scpi_data = self._parse_and_process_scpi_json(scpi_full_response_content, img_path)
                    all_scpi_json_output.extend(parsed_scpi_data)

                except Exception as scpi_e:
                    print(f"Error extracting SCPI commands from Markdown for '{os.path.basename(img_path)}': {scpi_e}")
                    all_scpi_json_output.append({"error": str(scpi_e), "image": os.path.basename(img_path)})

            print("\n--- All image analysis and SCPI command extraction complete ---")

            # 保存合并的 Markdown 报告
            basename = os.path.basename(self.input_pdf_path).split('.')[0]
            output_markdown_filename = os.path.join(self.output_dir, f"{basename}.md")
            with open(output_markdown_filename, "w", encoding="utf-8") as f:
                f.write("".join(all_markdown_output))
            print(f"Combined Markdown analysis report saved to: {output_markdown_filename}")

            # 保存提取的 SCPI JSON 数据
            output_json_filename = os.path.join(self.output_dir, f"{basename}.json")
            with open(output_json_filename, "w", encoding="utf-8") as f:
                json.dump(all_scpi_json_output, f, indent=4, ensure_ascii=False)
            print(f"All extracted SCPI commands JSON data saved to: {output_json_filename}")

            return output_markdown_filename, output_json_filename

        except Exception as e:
            # 捕获任何未预料的错误，打印，并返回空字符串或重新抛出带有更多信息的异常
            print(f"An unhandled error occurred during PDF processing: {e}")
            # 如果需要向上传播更详细的错误，可以抛出新的 HTTPException
            raise # 重新抛出异常，让 process_pdf_to_json 的 try-except 捕获



### How to Use the `PDFProcessor` Class
# Here's an example of how you can use this new class:

if __name__ == '__main__':
    # Define your PDF list and output directory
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
        r"D:\liuzhihao\MyProject\LLM\example\input\R&S\SMW200A_UserManual_en_38.pdf"
    ]

    # Choose a specific PDF to process, for example, the first one
    input_pdf_to_process = pdf_list[0]
    output_directory_for_results = r"D:\liuzhihao\MyProject\LLM\FirstTest\output"

    try:
        # Create an instance of the PDFProcessor
        processor = PDFProcessor(input_pdf_to_process, output_directory_for_results)

        # Call the main processing method
        # You can specify the Ollama models to use.
        # You can also pass a list of specific pages to process, e.g., pages_to_process=[10, 11, 12]
        # If pages_to_process is not provided, it will try to find relevant pages using basic info.
        processor.process_pdf(
            vision_model='qwen2.5vl:7b',
            text_extraction_model='qwen2.5:7b',
            # For demonstration, you might want to process a small set of specific pages
            # that are known to contain SCPI commands, or let it auto-detect.
            # Example: pages_to_process=[100, 101, 102]
        )
        print("\nPDF processing completed successfully!")

    except FileNotFoundError as e:
        print(f"Error: {e}")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")