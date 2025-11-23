from django.shortcuts import render, redirect
from django.contrib import messages
from .forms import TeacherLoginForm, StudentForm, ResultForm
from .models import TeacherProfile, Student, Result, Subject
from django.contrib.auth.decorators import login_required
from django.db.models import Sum

# Helper: get logged-in teacher
def get_logged_in_teacher(request):
    teacher_id = request.session.get('teacher_id')
    if not teacher_id:
        return None
    try:
        return TeacherProfile.objects.get(id=teacher_id)
    except TeacherProfile.DoesNotExist:
        request.session.flush()
        return None

# Teacher / EO Login
def teacher_login_view(request):
    if request.method == 'POST':
        form = TeacherLoginForm(request.POST)
        if form.is_valid():
            teacher = form.cleaned_data['teacher']
            request.session['teacher_id'] = teacher.id
            messages.success(request, f"Welcome, {teacher.name}!")
            return redirect('eo_dashboard' if teacher.is_eo else 'teacher_dashboard')
        else:
            messages.error(request, "Invalid login credentials.")
    else:
        form = TeacherLoginForm()
    return render(request, 'login.html', {'form': form})

# Logout
def teacher_logout(request):
    request.session.flush()
    messages.success(request, "Logged out successfully.")
    return redirect('teacher_login')

# Teacher Dashboard
def teacher_dashboard(request):
    teacher = get_logged_in_teacher(request)
    if not teacher:
        return redirect('teacher_login')
    students = Student.objects.filter(class_level=teacher.class_level)
    recent_results = Result.objects.filter(entered_by=teacher).order_by('-created_at')[:8]
    return render(request, 'teacher_dashboard.html', {
        'teacher': teacher,
        'students': students,
        'recent_results': recent_results
    })

# EO Dashboard
def eo_dashboard(request):
    teacher = get_logged_in_teacher(request)
    if not teacher:
        messages.error(request, "You must log in first.")
        return redirect('teacher_login')
    if not teacher.is_eo:
        messages.error(request, "Access denied. EO only.")
        return redirect('teacher_dashboard')
    return render(request, 'eo_dashboard.html', {'teacher': teacher})

# Add Student
def add_student(request):
    teacher = get_logged_in_teacher(request)
    if not teacher:
        return redirect('teacher_login')
    if request.method == 'POST':
        form = StudentForm(request.POST)
        if form.is_valid():
            student = form.save(commit=False)
            student.teacher = teacher
            student.class_level = teacher.class_level
            student.save()
            messages.success(request, f"Student {student} added successfully.")
            return redirect('view_students')
    else:
        form = StudentForm()
    return render(request, 'add_student.html', {
        'form': form,
        'teacher': teacher
    })

# View Students
def view_students(request):
    teacher = get_logged_in_teacher(request)
    if not teacher:
        return redirect('teacher_login')
    students = Student.objects.filter(class_level=teacher.class_level)
    return render(request, 'view_students.html', {
        'students': students,
        'teacher': teacher  # ✅ added so navbar shows Logout & name
    })

# Input Results
def input_results(request):
    teacher = get_logged_in_teacher(request)
    if not teacher:
        return redirect('teacher_login')

    # Defaults for pre-filling
    initial_data = {}
    if request.method == 'POST':
        form = ResultForm(request.POST)
        if form.is_valid():
            result = form.save(commit=False)
            if result.student.class_level != teacher.class_level:
                messages.error(request, "You can only enter results for your class.")
            else:
                result.entered_by = teacher
                result.save()
                messages.success(request, f"Result for {result.student} saved successfully.")

                # Keep Term, Session, Subject
                initial_data = {
                    'term': form.cleaned_data['term'],
                    'session': form.cleaned_data['session'],
                    'subject': form.cleaned_data['subject'].id
                }

                # Reset student and score fields
                form = ResultForm(initial=initial_data)
        else:
            messages.error(request, "Please fix the errors below.")
    else:
        form = ResultForm(initial=initial_data)

    # Limit student queryset to teacher's class
    form.fields['student'].queryset = Student.objects.filter(class_level=teacher.class_level)
    form.fields['subject'].queryset = Subject.objects.all()

    return render(request, 'input_results.html', {
        'form': form,
        'teacher': teacher
    })
# EO: View All Resultsfrom django.db.models import Sum, Avg
# from django.shortcuts import render, redirect
from django.http import HttpResponse
# from django.db.models import Avg
import csv

def view_all_results(request):
    teacher = get_logged_in_teacher(request)
    if not teacher:
        return redirect('teacher_login')
    if not teacher.is_eo:
        messages.error(request, "Access denied. EO only.")
        return redirect('teacher_dashboard')

    # CSV download (flat list)
    if request.GET.get("download") == "csv":
        results_qs = Result.objects.select_related('student', 'subject').order_by(
            'student__class_level', 'subject__name', 'student__last_name', 'student__first_name'
        )

        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = 'attachment; filename="all_results.csv"'
        writer = csv.writer(response)
        writer.writerow(['Student', 'Class', 'Subject', 'Total Score', 'Grade', 'Term', 'Session'])

        for r in results_qs:
            writer.writerow([
                f"{r.student.first_name} {r.student.last_name}",
                r.student.class_level,
                r.subject.name if r.subject else '',
                r.total_score,
                r.grade,
                r.term,
                r.session
            ])
        return response

    # Normal page render: group by class -> subjects and prepare full student data
    results_qs = Result.objects.select_related('student', 'subject').order_by(
        'student__class_level', 'student__last_name', 'student__first_name', 'subject__name'
    )

    # Get all subjects
    all_subjects = list(Subject.objects.values_list('name', flat=True).order_by('name'))

    # Group results by class
    classes = {}
    for r in results_qs:
        cls_name = r.student.class_level or "Unknown"
        if cls_name not in classes:
            classes[cls_name] = {
                'class_name': cls_name,
                'students': {},
                'term': r.term,
                'session': r.session,
                'scores': []
            }

        # Track all students in class
        stu = r.student
        if stu.id not in classes[cls_name]['students']:
            classes[cls_name]['students'][stu.id] = {
                'first_name': stu.first_name,
                'last_name': stu.last_name,
                'reg_no': stu.reg_no,
                'results_by_subject': {},
                'total_score': 0,
                'final_grade': ''
            }

        # Add result per subject
        classes[cls_name]['students'][stu.id]['results_by_subject'][r.subject.name] = {
            'score': r.total_score,
            'grade': r.grade
        }

        # Update student total score
        classes[cls_name]['students'][stu.id]['total_score'] += float(r.total_score)

        # Track for class average
        classes[cls_name]['scores'].append(float(r.total_score))

    # Compute final grade per student
    for cls_data in classes.values():
        for stu in cls_data['students'].values():
            total = stu['total_score']
            if total >= 70:
                stu['final_grade'] = 'A'
            elif total >= 60:
                stu['final_grade'] = 'B'
            elif total >= 50:
                stu['final_grade'] = 'C'
            elif total >= 45:
                stu['final_grade'] = 'D'
            elif total >= 40:
                stu['final_grade'] = 'E'
            else:
                stu['final_grade'] = 'F'

    # Convert classes to list for template
    classes_list = []
    for cls_name, cls_data in classes.items():
        classes_list.append({
            'class_name': cls_name,
            'students': list(cls_data['students'].values()),
            'all_subjects': all_subjects,
            'term': cls_data['term'],
            'session': cls_data['session'],
            'average': sum(cls_data['scores']) / len(cls_data['scores']) if cls_data['scores'] else 0
        })

    # Sort classes by name
    classes_list.sort(key=lambda c: c['class_name'])

    return render(request, 'eo_view_results.html', {
        'classes': classes_list,
        'teacher': teacher,
        'school_name': "Demonstration Secondary School (DSS), ABU Zaria",
        'report_description': "Overall Examination Report Sheet"
    })
def graded_students(request):
    teacher = get_logged_in_teacher(request)
    if not teacher:
        return redirect('teacher_login')

    graded = (
        Result.objects
        .filter(entered_by=teacher)
        .values(
            'subject__name',
            'student__id',
            'student__reg_no',
            'student__first_name',
            'student__last_name',
            'student__class_level'
        )
        .annotate(total_marks=Sum('total_score'))
        .order_by('subject__name')
    )

    grouped_by_subject = {}
    for item in graded:
        subject = item['subject__name']
        if subject not in grouped_by_subject:
            grouped_by_subject[subject] = []
        grouped_by_subject[subject].append(item)

    return render(request, 'graded_students.html', {
        'grouped_by_subject': grouped_by_subject,
        'teacher': teacher  # ✅ added
    })
