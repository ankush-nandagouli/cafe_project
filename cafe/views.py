from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required, user_passes_test
from django.db.models import Q, Count, Avg, Sum
from django.contrib import messages
from django.http import JsonResponse
from .models import Category, FoodItem, Order, OrderItem, Review
import json
from .models import User

def home(request):
    categories = Category.objects.filter(is_active=True)
    featured_items = FoodItem.objects.filter(is_featured=True, is_available=True)[:8]
    popular_items = FoodItem.objects.annotate(
        review_count=Count('review')
    ).filter(is_available=True).order_by('-review_count')[:6]

    context = {
        'categories': categories,
        'featured_items': featured_items,
        'popular_items': popular_items,
    }
    return render(request, 'cafe/home.html', context)


def menu(request):
    categories = Category.objects.filter(is_active=True).prefetch_related('food_items')
    query = request.GET.get('q')
    category_filter = request.GET.get('category')

    food_items = FoodItem.objects.filter(is_available=True)

    if query:
        food_items = food_items.filter(
            Q(name__icontains=query) |
            Q(description__icontains=query) |
            Q(ingredients__icontains=query)
        )

    if category_filter:
        food_items = food_items.filter(category__id=category_filter)

    context = {
        'categories': categories,
        'food_items': food_items,
        'search_query': query,
        'selected_category': category_filter,
    }
    return render(request, 'cafe/menu.html', context)


def food_detail(request, item_id):
    food_item = get_object_or_404(FoodItem, id=item_id, is_available=True)
    reviews = Review.objects.filter(food_item=food_item).select_related('customer')
    user_review = None

    if request.user.is_authenticated:
        user_review = Review.objects.filter(customer=request.user, food_item=food_item).first()

    # Calculate average rating
    avg_rating = reviews.aggregate(Avg('rating'))['rating__avg'] or 0

    context = {
        'item': food_item,
        'reviews': reviews,
        'user_review': user_review,
        'avg_rating': round(avg_rating, 1),
    }
    return render(request, 'cafe/food_detail.html', context)


@login_required
def add_to_cart(request, item_id):
    if request.method == 'POST':
        food_item = get_object_or_404(FoodItem, id=item_id, is_available=True)
        cart = request.session.get('cart', {})

        item_id_str = str(item_id)
        if item_id_str in cart:
            cart[item_id_str]['quantity'] += 1
        else:
            cart[item_id_str] = {
                'name': food_item.name,
                'price': str(food_item.price),
                'quantity': 1,
                'image': food_item.image.url if food_item.image else '',
            }

        request.session['cart'] = cart
        messages.success(request, f'{food_item.name} added to cart!')

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'success': True, 'cart_count': len(cart)})

        return redirect('menu')

    return redirect('menu')


@login_required
def view_cart(request):
    cart = request.session.get('cart', {})
    cart_items = []
    total = 0

    for item_id, item_data in cart.items():
        item_total = float(item_data['price']) * item_data['quantity']
        cart_items.append({
            'id': item_id,
            'name': item_data['name'],
            'price': float(item_data['price']),
            'quantity': item_data['quantity'],
            'total': item_total,
            'image': item_data.get('image', ''),
        })
        total += item_total

    context = {
        'cart_items': cart_items,
        'total': total,
    }
    return render(request, 'cafe/cart.html', context)


@login_required
def update_cart(request, item_id):
    if request.method == 'POST':
        cart = request.session.get('cart', {})
        item_id_str = str(item_id)
        action = request.POST.get('action')

        if item_id_str in cart:
            if action == 'increment':
                cart[item_id_str]['quantity'] += 1
            elif action == 'decrement':
                cart[item_id_str]['quantity'] -= 1
                if cart[item_id_str]['quantity'] <= 0:
                    del cart[item_id_str]
            elif action == 'remove':
                del cart[item_id_str]

        request.session['cart'] = cart
        messages.success(request, 'Cart updated!')

        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'success': True})

        return redirect('view_cart')

    return redirect('view_cart')


@login_required
def checkout(request):
    cart = request.session.get('cart', {})
    if not cart:
        messages.warning(request, 'Your cart is empty!')
        return redirect('menu')

    cart_items = []
    total = 0

    for item_id, item_data in cart.items():
        food_item = FoodItem.objects.get(id=item_id)
        item_total = float(item_data['price']) * item_data['quantity']
        cart_items.append({
            'food_item': food_item,
            'quantity': item_data['quantity'],
            'total': item_total,
        })
        total += item_total

    if request.method == 'POST':
        # Create order
        order = Order.objects.create(
            customer=request.user,
            total_amount=total,
            special_instructions=request.POST.get('special_instructions', '')
        )

        # Create order items
        for cart_item in cart_items:
            OrderItem.objects.create(
                order=order,
                food_item=cart_item['food_item'],
                quantity=cart_item['quantity'],
                price=cart_item['food_item'].price
            )

        # Clear cart
        request.session['cart'] = {}
        messages.success(request, f'Order #{order.id} placed successfully! You will pay cash on delivery.')
        return redirect('order_confirmation', order_id=order.id)

    context = {
        'cart_items': cart_items,
        'total': total,
    }
    return render(request, 'cafe/checkout.html', context)


@login_required
def order_confirmation(request, order_id):
    order = get_object_or_404(Order, id=order_id, customer=request.user)
    return render(request, 'cafe/order_confirmation.html', {'order': order})


@login_required
def order_history(request):
    orders = Order.objects.filter(customer=request.user).order_by('-created_at')
    return render(request, 'cafe/order_history.html', {'orders': orders})


@login_required
def add_review(request, item_id):
    if request.method == 'POST':
        food_item = get_object_or_404(FoodItem, id=item_id)
        rating = request.POST.get('rating')
        comment = request.POST.get('comment')

        review, created = Review.objects.update_or_create(
            customer=request.user,
            food_item=food_item,
            defaults={
                'rating': rating,
                'comment': comment
            }
        )

        messages.success(request, 'Review submitted successfully!')
        return redirect('food_detail', item_id=item_id)

    return redirect('food_detail', item_id=item_id)


def is_admin(user):
    return user.is_staff


@login_required
@user_passes_test(is_admin)
def dashboard(request):
    # Analytics data
    total_orders = Order.objects.count()
    total_revenue = Order.objects.filter(status='completed').aggregate(Sum('total_amount'))[
                        'total_amount__sum'] or 0
    pending_orders = Order.objects.filter(status='pending').count()
    total_customers = User.objects.filter(is_staff=False).count()

    # Popular items
    popular_items = FoodItem.objects.annotate(
        order_count=Count('orderitem')
    ).filter(is_available=True).order_by('-order_count')[:5]

    # Recent orders
    recent_orders = Order.objects.select_related('customer').prefetch_related('items').order_by('-created_at')[:10]

    context = {
        'total_orders': total_orders,
        'total_revenue': total_revenue,
        'pending_orders': pending_orders,
        'total_customers': total_customers,
        'popular_items': popular_items,
        'recent_orders': recent_orders,
    }
    return render(request, 'cafe/admin_dashboard.html', context)