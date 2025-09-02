import os
import sys
import emoji
from treelib import Tree

def get_file_emoji(filename):
    """根据文件扩展名返回对应的 Emoji"""
    ext = os.path.splitext(filename)[1].lower()
    emojis = {
        # 常见文件类型的 Emoji 映射
        '.py': '🐍',
        '.ipynb': '📓',
        '.md': '📄',
        '.txt': '📄',
        '.pdf': '📕',
        '.jpg': '🖼️',
        '.png': '🖼️',
        '.json': '📊',
        '.csv': '📊',
        '.html': '🌐',
        '.css': '🎨',
        '.js': '💻',
        '.gitignore': '🚫',
        '.git': '🐙',
        '.zip': '🗜️',
    }
    return emojis.get(ext, '📄')  # 默认返回文档图标

def generate_tree(path='.', max_depth=3, show_hidden=False):
    """生成带 Emoji 的目录树"""
    tree = Tree()
    root_name = os.path.basename(os.path.abspath(path))
    tree.create_node(f"📁 {root_name}", path)

    def add_nodes(current_path, parent_node, current_depth):
        if current_depth > max_depth:
            return
        try:
            items = sorted(os.listdir(current_path))
            for item in items:
                # 跳过隐藏文件，除非指定显示
                if not show_hidden and item.startswith('.'):
                    continue
                item_path = os.path.join(current_path, item)
                if os.path.isdir(item_path):
                    # 目录节点
                    node = tree.create_node(
                        f"📁 {item}",
                        item_path,
                        parent=parent_node
                    )
                    add_nodes(item_path, item_path, current_depth + 1)
                else:
                    # 文件节点（带 Emoji）
                    emoji_icon = get_file_emoji(item)
                    tree.create_node(
                        f"{emoji_icon} {item}",
                        item_path,
                        parent=parent_node
                    )
        except PermissionError:
            tree.create_node("🔒 Permission Denied", item_path, parent=parent_node)
        except Exception as e:
            tree.create_node(f"❌ Error: {str(e)}", item_path, parent=parent_node)

    add_nodes(path, path, 1)
    return tree

if __name__ == "__main__":
    # 获取命令行参数
    target_path = sys.argv[1] if len(sys.argv) > 1 else '.'
    max_depth = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    show_hidden = '--hidden' in sys.argv

    # 生成并打印目录树
    tree = generate_tree(target_path, max_depth, show_hidden)
    print(tree.show())

# # 生成当前目录的树（默认深度 3）
# python tree_gen.py
#
# # 生成指定目录的树
# python tree_gen.py D:\my_project
#
# # 指定深度为 5
# python tree_gen.py D:\my_project 5
#
# # 显示隐藏文件
# python tree_gen.py --hidden