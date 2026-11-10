"""Apply local database migrations without printing configuration."""
from backend.db import initialize
if __name__ == '__main__':
    initialize()
    print('数据库迁移已完成')
