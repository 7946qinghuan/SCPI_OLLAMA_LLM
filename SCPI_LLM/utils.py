import os
import re
from typing import List


def read_full_text(file_path):
    """读取txt文件的全部内容"""
    try:
        # 以只读模式打开文件，使用UTF-8编码
        with open(file_path, 'r', encoding='utf-8') as file:
            # 读取全部内容
            content = file.read()
            return content
    except FileNotFoundError:
        print(f"错误：文件 '{file_path}' 不存在")
        return None
    except UnicodeDecodeError:
        print(f"错误：文件 '{file_path}' 不是UTF-8编码，请尝试指定其他编码")
        return None
    except Exception as e:
        print(f"错误：读取文件时发生意外错误 - {e}")
        return None

def extract_and_sort_images(folder_path: str, sort_by: str = "name", reverse: bool = False) -> List[str]:
    """
    从指定文件夹中提取所有图片文件并按指定方式排序

    参数:
        folder_path: 要搜索的文件夹路径
        sort_by: 排序方式，可选值: "name"(文件名), "size"(文件大小), "date"(修改日期)
        reverse: 是否降序排序

    返回:
        排序后的图片文件路径列表
    """
    # 支持的图片格式
    image_extensions = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.tiff', '.svg'}

    # 检查文件夹是否存在
    if not os.path.exists(folder_path):
        raise FileNotFoundError(f"文件夹不存在: {folder_path}")

    # 获取所有图片文件
    image_files = []
    for root, _, files in os.walk(folder_path):
        for file in files:
            file_path = os.path.join(root, file)
            file_extension = os.path.splitext(file)[1].lower()

            # 检查文件是否为图片
            if file_extension in image_extensions and os.path.isfile(file_path):
                image_files.append(file_path)

    # 根据sort_by参数排序
    if sort_by == "name":
        # 按文件名排序（自然排序，处理数字部分）
        def natural_sort_key(s):
            return [int(text) if text.isdigit() else text.lower()
                    for text in re.split(r'(\d+)', s)]

        image_files.sort(key=lambda x: natural_sort_key(os.path.basename(x)), reverse=reverse)

    elif sort_by == "size":
        # 按文件大小排序
        image_files.sort(key=lambda x: os.path.getsize(x), reverse=reverse)

    elif sort_by == "date":
        # 按修改日期排序
        image_files.sort(key=lambda x: os.path.getmtime(x), reverse=reverse)

    return image_files
