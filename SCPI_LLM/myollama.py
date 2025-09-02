import base64
import json
import requests
import time
import importlib
from collections import deque
import re


class BaseOllamaClient(object):
    def __init__(self, base_url: str = "http://localhost:11434/api/", show_metrics_default: bool = False) -> None:
        """
        初始化 Ollama 客户端的基类。

        :param base_url (str, optional): Ollama API 的基础 URL，默认为"http://localhost:11434/api/"。
        :param show_metrics_default (bool, optional): 默认是否打印性能指标（如Token计数、耗时）。
                                                        可以在调用具体方法时覆盖。
        """
        self.base_url = base_url
        self.model = None
        self.show_metrics_default = show_metrics_default

    def set_model(self, model: str) -> None:
        """
        设置或更改要使用的 Ollama 模型。

        :param model (str): 要使用的模型名称 (例如 "mistral:7b", "gemma:latest")。
        """
        self.model = model

    def _send_ollama_request(self, endpoint: str, data: dict, is_print: bool, stream: bool, show_metrics: bool,
                             detect_repeat: bool = False, repeat_buffer_size: int = 5,
                             min_repeat_length: int = 5) -> dict:
        """
        内部方法：向 Ollama API 发送实际的 HTTP 请求并处理响应。
        封装了重复的请求发送、错误处理和 Token 计数打印逻辑。
        支持流式响应和动态重复检测。

        :param endpoint (str): API 的具体端点，例如 "generate" 或 "chat"。
        :param data (dict): 包含模型请求参数的字典。
        :param is_print (bool): 是否打印模型生成的文本内容。
        :param stream (bool): 是否流式处理响应。
        :param show_metrics (bool): 是否打印 Token 计数、耗时等性能指标。
        :param detect_repeat (bool): 是否启用动态重复检测并在检测到重复时停止。
        :param repeat_buffer_size (int): 用于重复检测的缓冲区大小（最近的N个完整行）。
        :param min_repeat_length (int): 触发重复检测的最小重复文本片段长度（针对行）。

        :return
            dict: 包含模型生成文本和 token 信息的字典。
                    键 'response' 包含生成的文本。
                    键 'full_result' 包含 Ollama API 的完整响应（包括 token counts）。
                    如果发生错误，'response' 可能为空字符串。
        """
        if self.model is None:
            if is_print:
                print("错误: 请先使用 set_model() 方法设置 Ollama 模型。")
            return {"response": "", "full_result": {}}

        headers = {"Content-Type": "application/json"}
        generated_text = ""
        full_result_data = {}

        start_time_request = time.time()

        # 初始化重复检测缓冲区 (基于行)
        if stream and detect_repeat:
            line_repeat_buffer = deque(maxlen=repeat_buffer_size)
            current_line_buffer = ""  # 临时缓冲区，用于累积一行内容

        try:
            request_url = f"{self.base_url}{endpoint}"
            response = requests.post(request_url, headers=headers, data=json.dumps(data), stream=stream)
            response.raise_for_status()  # 检查 HTTP 状态码是否表示成功

            if stream:
                for line_chunk in response.iter_lines():  # 重命名为 line_chunk 以避免混淆
                    if line_chunk:
                        try:
                            json_data = json.loads(line_chunk.decode('utf-8'))

                            part = ""
                            if endpoint == "chat":
                                # 对于 /api/chat 接口，内容在 message.content
                                message_data = json_data.get('message', {})
                                part = message_data.get('content', '')
                            elif endpoint == "generate":
                                # 对于 /api/generate 接口，内容在 response
                                part = json_data.get('response', '')

                            if not part and not json_data.get('done'):  # 如果 part 为空且不是 done 信号，则跳过
                                continue

                            generated_text += part
                            if is_print:  # 仅在 is_print 为 True 时打印内容
                                print(part, end='', flush=True)

                            # ------------------- 动态重复检测逻辑 (基于行) -------------------
                            if detect_repeat:
                                for char in part:
                                    current_line_buffer += char
                                    if char == '\n':  # 检测到换行符，认为一行结束
                                        # 使用 strip() 移除行首尾的空白符，以便更准确地检测重复行
                                        stripped_line = current_line_buffer.strip()

                                        if stripped_line:  # 如果是有效行（非空行）
                                            line_repeat_buffer.append(stripped_line)
                                            # print(f"DEBUG: Added line '{stripped_line}' to buffer. Buffer: {list(line_repeat_buffer)}") # 调试输出

                                            if len(line_repeat_buffer) == repeat_buffer_size:
                                                first_line_in_buffer = line_repeat_buffer[0]
                                                # 检查缓冲区内的所有行是否都相同，并且长度达到阈值
                                                if len(first_line_in_buffer) >= min_repeat_length and all(
                                                        l == first_line_in_buffer for l in line_repeat_buffer):
                                                    if is_print:
                                                        print(
                                                            f"\n--- 动态重复检测: 发现连续 {repeat_buffer_size} 次重复 '{first_line_in_buffer[:50]}...'，停止生成。---",
                                                            flush=True)
                                                    # 模拟 'done' 信号，以便获取 token counts
                                                    full_result_data = json_data  # 使用当前帧的json_data作为full_result_data
                                                    break  # 提前停止循环 (跳出 for line_chunk循环)
                                        current_line_buffer = ""  # 重置行缓冲区

                                # 如果遇到 'done' 信号，即使重复检测没有触发，也应结束流
                                if json_data.get('done'):
                                    full_result_data = json_data  # 存储包含 done 信息的最终结果
                                    break  # 结束循环 (跳出 for line_chunk 循环)

                            # 如果不进行重复检测，或者重复检测没有触发，则继续处理 done 信号
                            elif json_data.get('done'):
                                full_result_data = json_data
                                break
                            # -----------------------------------------------------------------

                        except json.JSONDecodeError:
                            if is_print:  # 错误信息也受 is_print 控制，因为是关于内容处理的错误
                                print(f"错误: 无法解析 Ollama API 的流式 JSON 响应片段: {line_chunk.decode('utf-8')}")
                            continue  # 即使有部分错误也尝试继续，避免中断整个流

                # 流式结束后，处理可能剩余在 current_line_buffer 中的内容 (如果最后没有换行符)
                # 这部分主要用于确保即使最后没有换行，也能把剩余文本加入 generated_text
                # 但对于重复检测来说，大部分重复场景会在遇到换行时就触发
                if stream and detect_repeat and current_line_buffer.strip():
                    stripped_line = current_line_buffer.strip()
                    if stripped_line:
                        line_repeat_buffer.append(stripped_line)
                        # 这里可以再做一次最终检测，以防模型在结束前恰好达到重复，但没有以换行符结尾
                        if len(line_repeat_buffer) == repeat_buffer_size:
                            first_line_in_buffer = line_repeat_buffer[0]
                            if len(first_line_in_buffer) >= min_repeat_length and all(
                                    l == first_line_in_buffer for l in line_repeat_buffer):
                                if is_print:
                                    print(
                                        f"\n--- 动态重复检测: 流式结束时发现连续 {repeat_buffer_size} 次重复 '{first_line_in_buffer[:50]}...'，停止生成。---",
                                        flush=True)

                # 在流式模式下，Token 计数信息在最后一个 'done: true' 的 JSON 对象中
                # 如果是提前停止，full_result_data可能不包含所有token信息，但会包含最后一次获取到的
                prompt_eval_count = full_result_data.get("prompt_eval_count")
                eval_count = full_result_data.get("eval_count")
            else:  # 非流式模式，一次性解析
                result = response.json()

                if endpoint == "chat":
                    # 对于 /api/chat 接口，内容在 message.content
                    message_data = result.get('message', {})
                    generated_text = message_data.get('content', '').strip()
                elif endpoint == "generate":
                    # 对于 /api/generate 接口，内容在 response
                    generated_text = result.get("response", "").strip()

                prompt_eval_count = result.get("prompt_eval_count")
                eval_count = result.get("eval_count")
                full_result_data = result  # 在非流式模式下，直接存储整个结果

            end_time_request = time.time()  # 记录请求结束时间
            request_duration = end_time_request - start_time_request

            # -------------------- 指标打印逻辑 --------------------
            if show_metrics and (prompt_eval_count is not None and eval_count is not None):
                print(f"\n--- Ollama Metrics ({endpoint}) ---")
                print(f"Prompt Tokens: {prompt_eval_count}")
                print(f"Generated Tokens: {eval_count}")
                print(f"Total Tokens: {prompt_eval_count + eval_count}")
                print(f"Request Duration: {request_duration:.2f} seconds")
                print(f"------------------------------------")
            # ---------------------------------------------------

            return {"response": generated_text, "full_result": full_result_data}

        except requests.exceptions.ConnectionError:
            if is_print or show_metrics:  # 任何一方需要打印，就打印错误
                print(f"错误: 无法连接到 Ollama 服务。请确保 Ollama 正在运行在 {request_url}。")
            return {"response": "", "full_result": {}}
        except requests.exceptions.HTTPError as e:
            if is_print or show_metrics:
                print(f"HTTP 请求 Ollama API 时发生错误: {e.response.status_code} - {e.response.text}")
            return {"response": "", "full_result": {}}
        except requests.exceptions.RequestException as e:
            if is_print or show_metrics:
                print(f"请求 Ollama API 时发生未知错误: {e}")
            return {"response": "", "full_result": {}}
        except json.JSONDecodeError:
            if is_print or show_metrics:
                print("错误: 无法解析 Ollama API 的 JSON 响应。")
            return {"response": "", "full_result": {}}
        except Exception as e:  # 捕获其他未知错误
            if is_print or show_metrics:
                print(f"发生未知错误: {e}")
            return {"response": "", "full_result": {}}


class OllamaGenerateClient(BaseOllamaClient):
    def __init__(self, base_url: str = "http://127.0.0.1:11434/api/", show_metrics_default: bool = False) -> None:
        super().__init__(base_url, show_metrics_default)
        self.generate_endpoint = "generate"

    def generate(self, prompt: str, images: list = None, stream: bool = False, temperature: float = 0.5,
                 is_print: bool = True, show_metrics: bool = None,
                 detect_repeat: bool = False, repeat_buffer_size: int = 5, min_repeat_length: int = 5, **kwargs) -> str: # Reverted return type to str
        """
        使用 Ollama 的 /generate 端点生成文本，支持多模态输入（图像）。

        :param prompt (str): 用于文本生成的提示。
        :param images (list, optional): 图像文件路径列表或原始字节列表。
                                         图像会被编码为 base64 字符串。
                                         例如：["path/to/image.jpg", b"image_bytes"]
        :param stream (bool, optional): 是否流式处理响应。
        :param temperature (float, optional): 控制生成文本的随机性。
        :param is_print (bool, optional): 是否打印模型生成的文本内容。
        :param show_metrics (bool, optional): 是否打印 Token 计数、耗时等性能指标。如果为 None，则使用实例的 show_metrics_default。
        :param detect_repeat (bool): 是否启用动态重复检测并在检测到重复时停止。
        :param repeat_buffer_size (int): 用于重复检测的缓冲区大小（最近的N个完整行）。
        :param min_repeat_length (int): 触发重复检测的最小重复文本片段长度（针对行）。
        :param kwargs: 其他传递给 Ollama API 的参数。

        :return
            str: 模型生成的文本。
        """
        if self.model is None:
            raise ValueError("错误: 请先使用 set_model() 方法设置 Ollama 模型。")

        final_show_metrics = self.show_metrics_default if show_metrics is None else show_metrics

        data = {
            "model": self.model,
            "prompt": prompt,
            "stream": stream,
            "temperature": temperature,
        }
        data.update(kwargs)

        if images:
            encoded_images = []
            for img_input in images:
                encoded_string = None
                if isinstance(img_input, str):  # If it's a string, assume it's a file path
                    try:
                        with open(img_input, "rb") as image_file:
                            encoded_string = base64.b64encode(image_file.read()).decode('utf-8')
                    except FileNotFoundError:
                        if is_print or final_show_metrics:
                            print(f"错误: 图像文件 '{img_input}' 未找到。跳过此图像。")
                        continue
                    except Exception as e:
                        if is_print or final_show_metrics:
                            print(f"错误: 读取图像文件 '{img_input}' 时发生错误: {e}。跳过此图像。")
                        continue
                elif isinstance(img_input, bytes):  # If it's bytes, assume it's raw image data
                    encoded_string = base64.b64encode(img_input).decode('utf-8')
                else: # Handle unsupported types
                    if is_print or final_show_metrics:
                        print(
                            f"错误: 不支持的图像输入类型 '{type(img_input)}'。图像应为文件路径字符串或原始字节。跳过此图像。")
                    continue

                if encoded_string:
                    encoded_images.append(encoded_string)
            data["images"] = encoded_images

        response_data = self._send_ollama_request(self.generate_endpoint, data, is_print, stream, final_show_metrics,
                                                  detect_repeat, repeat_buffer_size, min_repeat_length)
        generated_text = response_data.get("response", "") # Extract text from the dict

        if not stream and is_print and generated_text: # Re-add print for non-stream if needed
            print(f"Response:\n{generated_text}\n")
        return generated_text # Return only the string


class OllamaChatClient(BaseOllamaClient):
    def __init__(self, base_url: str = "http://localhost:11434/api/", show_metrics_default: bool = False) -> None:
        super().__init__(base_url, show_metrics_default)
        self.chat_endpoint = "chat"

    def chat(self, messages: list, stream: bool = False, temperature: float = 0.5, is_print: bool = True,
             show_metrics: bool = None,
             detect_repeat: bool = False, repeat_buffer_size: int = 5, min_repeat_length: int = 5, **kwargs) -> str: # Reverted return type to str
        """
        向 Ollama API 发送多轮对话请求。

        :param messages (list): 对话消息列表，每个元素为 {"role": "user/assistant/system", "content": "message"}.
                                例如: [{"role": "user", "content": "Hello!"}]
                                也可以在消息中包含图片: {"role": "user", "content": "...", "images": ["base64_encoded_image"]}
        :param stream (bool): 是否流式获取响应。
        :param temperature (float): 生成文本的随机性。
        :param is_print (bool): 是否打印模型生成的文本内容。
        :param show_metrics (bool, optional): 是否打印性能指标。如果为None，则使用实例默认值。
        :param detect_repeat (bool): 是否启用动态重复检测并在检测到重复时停止。
        :param repeat_buffer_size (int): 用于重复检测的缓冲区大小（最近的N个完整行）。
        :param min_repeat_length (int): 触发重复检测的最小重复文本片段长度（针对行）。
        :param kwargs: 额外的 Ollama chat API 参数，例如 num_predict, stop 等。

        :return
            str: 模型生成的响应文本。
        """
        if self.model is None:
            raise ValueError("错误: 请先使用 set_model() 方法设置 Ollama 模型。")

        final_show_metrics = self.show_metrics_default if show_metrics is None else show_metrics

        data = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "temperature": temperature,
        }
        data.update(kwargs)

        # 预处理 messages 列表中的图片
        processed_messages = []
        for msg in messages:
            if 'images' in msg and msg['images']:
                new_msg = msg.copy()
                encoded_images = []
                for img_input in new_msg['images']:
                    encoded_string = None
                    if isinstance(img_input, str):  # If it's a string, assume it's a file path
                        try:
                            with open(img_input, "rb") as image_file:
                                encoded_string = base64.b64encode(image_file.read()).decode('utf-8')
                        except FileNotFoundError:
                            if is_print or final_show_metrics:
                                print(f"错误: 图像文件 '{img_input}' 未找到。跳过此图像。")
                            continue
                        except Exception as e:
                            if is_print or final_show_metrics:
                                print(f"错误: 读取图像文件 '{img_input}' 时发生错误: {e}。跳过此图像。")
                            continue
                    elif isinstance(img_input, bytes):  # If it's bytes, assume it's raw image data
                        encoded_string = base64.b64encode(img_input).decode('utf-8')
                    else:
                        if is_print or final_show_metrics:
                            print(
                                f"错误: 不支持的图像输入类型 '{type(img_input)}'。图像应为文件路径字符串或原始字节。跳过此图像。")
                        continue

                    if encoded_string:
                        encoded_images.append(encoded_string)
                new_msg['images'] = encoded_images
                processed_messages.append(new_msg)
            else:
                processed_messages.append(msg)

        data["messages"] = processed_messages  # 将处理后的 messages 赋值给 data

        response_data = self._send_ollama_request(self.chat_endpoint, data, is_print, stream, final_show_metrics,
                                                  detect_repeat, repeat_buffer_size, min_repeat_length)
        generated_text = response_data.get("response", "") # Extract text from the dict
        if not stream and is_print and generated_text: # Re-add print for non-stream if needed
            print(f"Response:\n{generated_text}\n")
        return generated_text # Return only the string


# 以下是用于测试和演示的代码，可以放在一个单独的测试文件或主运行脚本中
if __name__ == "__main__":
    start_time_total = time.time()  # 记录整个脚本运行时间
    ollama_base_url = "http://localhost:11434/api/"  # 你的 Ollama 服务地址

    print("--- 测试 OllamaGenerateClient ---")
    generate_client = OllamaGenerateClient(ollama_base_url, show_metrics_default=True)
    generate_client.set_model(model="qwen2.5vl:7b") # Ensure you use a multimodal model for image tests

    # Example: Generate API With Text
    print("\n--- 生成纯文本 ---")
    gen_text_result = generate_client.generate( # Now returns str
        prompt="请用中文写一段关于夏天的短文，字数不超过100字。",
        temperature=0.7,
        stream=True, # Stream still prints to console
        num_predict=128,
        is_print=True,
        show_metrics=True
    )
    print(f"\n[Generated Text Result]: {gen_text_result}")


    # Example: Generate API With Image (from file path)
    print("\n--- 生成图像描述 (从文件路径) ---")
    test_image_paths = [
        r"D:\liuzhihao\StudyDoc\other\flower.jpg",
        r"D:\liuzhihao\StudyDoc\other\shangan.jpg",
        r"D:\liuzhihao\MyProject\LLM\example\img_2.png",
        r"D:\liuzhihao\MyProject\LLM\FirstTest\output\images\1466系列信号发生器程控手册.pdf_page_80.png",
        r"D:\liuzhihao\MyProject\LLM\FirstTest\output\images\1466系列信号发生器程控手册.pdf_page_200.png"
    ]
    prompt_image_gen = "这张图片里有什么？请详细描述。"
    if test_image_paths[0]:
        try:
            print(f"正在尝试使用图片文件: {test_image_paths[0]}")
            gen_image_file_result = generate_client.generate( # Now returns str
                prompt=prompt_image_gen,
                images=[test_image_paths[0]], # Pass file path
                stream=True,
                temperature=0.5,
                num_predict=4096,
                is_print=True,
                show_metrics=True,
                detect_repeat=True
            )
            print(f"\n[Generated Image Desc Result (from file)]: {gen_image_file_result}")
        except Exception as e:
            print(f"处理图片或调用llava模型时发生错误: {e}")
    else:
        print("跳过图像描述测试 (文件路径)：未提供有效图片路径。")

    # Example: Generate API With Image (from bytes)
    print("\n--- 生成图像描述 (从字节数据) ---")
    try:
        dummy_image_path = test_image_paths[1]
        if dummy_image_path:
            with open(dummy_image_path, "rb") as f:
                image_bytes = f.read()
            print(f"正在尝试使用字节数据 (从文件 '{dummy_image_path}' 加载): {image_bytes[:50]}...")
            gen_image_bytes_result = generate_client.generate( # Now returns str
                prompt="这张图片中显示了什么?",
                images=[image_bytes], # Pass bytes data directly
                stream=True,
                temperature=0.5,
                num_predict=1024,
                is_print=True,
                show_metrics=True
            )
            print(f"\n[Generated Image Desc Result (from bytes)]: {gen_image_bytes_result}")
        else:
            print("跳过图像描述测试 (字节数据)：未提供用于生成字节的图片路径。")
    except Exception as e:
        print(f"生成图像描述 (从字节数据) 时发生错误: {e}")


    print("\n--- 测试 OllamaChatClient ---")
    chat_client = OllamaChatClient(ollama_base_url)
    chat_client.set_model("qwen2.5vl:7b") # Ensure you use a multimodal model for chat with images

    # Example: Multiple rounds of chat (text-only)
    print("\n--- 进行多轮对话 (纯文本) ---")
    messages_history_text_only = [
        {"role": "user", "content": "你好，能给我推荐一个适合夏天阅读的中文小说吗？"},
    ]
    chat_response_1 = chat_client.chat(messages_history_text_only, stream=True, temperature=0.7, is_print=True, show_metrics=True) # Now returns str
    messages_history_text_only.append({"role": "assistant", "content": chat_response_1})
    print(f"\n[Chat Response 1]: {chat_response_1}")

    user_input_2 = "我更喜欢爱情题材的，有什么推荐吗？"
    messages_history_text_only.append({"role": "user", "content": user_input_2})
    chat_response_2 = chat_client.chat(messages_history_text_only, stream=True, top_k=50, is_print=True, show_metrics=True) # Now returns str
    messages_history_text_only.append({"role": "assistant", "content": chat_response_2})
    print(f"\n[Chat Response 2]: {chat_response_2}")


    # Example: Chat with image (from file path)
    print(f"\n--- 进行带图像的对话 (从文件路径): {test_image_paths[2]} ---")
    messages_history_with_image_file = []
    user_message_with_image_file = {
        "role": "user",
        "content": "这张图片里有什么？请详细描述。",
        "images": [test_image_paths[2]]
    }
    messages_history_with_image_file.append(user_message_with_image_file)
    chat_response_3 = chat_client.chat(messages_history_with_image_file, stream=True, is_print=True, show_metrics=True) # Now returns str
    messages_history_with_image_file.append({"role": "assistant", "content": chat_response_3})
    print(f"\n[Chat Response 3 (from file)]: {chat_response_3}")

    # Example: Chat with image (from bytes)
    print(f"\n--- 进行带图像的对话 (从字节数据): {test_image_paths[3]} ---")
    messages_history_with_image_bytes = []
    try:
        dummy_image_path_chat = test_image_paths[3]
        if dummy_image_path_chat:
            with open(dummy_image_path_chat, "rb") as f:
                image_bytes_chat = f.read()
            user_message_with_image_bytes = {
                "role": "user",
                "content": "这张图片有什么重要信息？",
                "images": [image_bytes_chat]
            }
            messages_history_with_image_bytes.append(user_message_with_image_bytes)
            chat_response_4 = chat_client.chat(messages_history_with_image_bytes, stream=True, is_print=True, show_metrics=True) # Now returns str
            messages_history_with_image_bytes.append({"role": "assistant", "content": chat_response_4})
            print(f"\n[Chat Response 4 (from bytes)]: {chat_response_4}")
        else:
            print("跳过带图像的对话测试 (字节数据)：未提供用于生成字节的图片路径。")
    except Exception as e:
        print(f"进行带图像的对话 (从字节数据) 时发生错误: {e}")


    print("\n--- 对话结束 ---")
    print("\n--- 完整对话历史示例 (纯文本): ---")
    for msg in messages_history_text_only:
        print(f"  {msg['role'].capitalize()}: {msg['content']}")
        print("\n")

    print("\n--- 完整对话历史示例 (含图片文件): ---")
    for msg in messages_history_with_image_file:
        display_content = msg.get('content', '')
        if 'images' in msg and msg['images']:
            display_content += f" (包含 {len(msg['images'])} 张图片)"
        print(f"  {msg['role'].capitalize()}: {display_content}")
        print("\n")

    print("\n--- 完整对话历史示例 (含图片字节): ---")
    for msg in messages_history_with_image_bytes:
        display_content = msg.get('content', '')
        if 'images' in msg and msg['images']:
            display_content += f" (包含 {len(msg['images'])} 张图片)"
        print(f"  {msg['role'].capitalize()}: {display_content}")
        print("\n")

    end_time_total = time.time()
    total_duration = (end_time_total - start_time_total)
    print(f"\n总共耗时: {total_duration:.2f} 秒.")